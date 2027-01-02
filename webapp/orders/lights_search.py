"""Lights-Ordner einer Nacht suchen (Ablaufplan: docs/lights-zuordnung.drawio.svg).

Gesucht wird nach dem Datum im Ordnernamen, in den Hauptordnern des Teleskops.
Die Nextcloud sucht mit einer Anfrage je Hauptordner (WebDAV ``SEARCH``); geht
das nicht (``file://`` oder Fehler), werden die Ordner einzeln gelesen. Objektname
und Mosaik-Panel werden nur aus Ordnernamen gelesen. Geschrieben wird nichts.
"""
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Optional

from flask import current_app

from webapp.orders.lights_storage import (
    LightsStorageError, list_folder, search_folders, telescope_in_path)

log = logging.getLogger(__name__)

# Ohne SEARCH: so viele Ebenen unter dem Hauptordner (Projekt/Nacht) werden gelesen
SEARCH_LEVELS = 2
# gleichzeitige Anfragen an die Nextcloud
WORKERS = 8

_DATE_FORMATS = ('%Y{0}%m{0}%d', '%y{0}%m{0}%d', '%d{0}%m{0}%Y', '%d{0}%m{0}%y')
_SEPARATORS = ('-', '_', '.', '')
# "Feld 1", "Panel2" oder ein einzelnes F bzw. P mit Zahl ("_F3_", "RhoOphF1", "_P1")
_PANEL = re.compile(r'(?i:panel|feld)[\s_-]*(\d{1,3})(?!\d)'
                    r'|(?:(?<![A-Za-z0-9])|(?<=[a-z]))[FP](\d{1,3})(?![A-Za-z0-9])')


@dataclass
class NightFolder:
    """One folder of a night."""
    path: str
    has_target: bool            # Objektname steht im Pfad
    panel: Optional[int] = None


def date_texts(night):
    """Return all spellings of a date that are used in folder names, e.g. ``261022``."""
    return [night.strftime(pattern.format(separator))
            for pattern in _DATE_FORMATS for separator in _SEPARATORS]


def _date_pattern(night):
    """Return the regular expression for a date in a folder name, without adjacent digits."""
    return re.compile(r'(?<!\d)(?:' + '|'.join(map(re.escape, date_texts(night))) + r')(?!\d)')


def _target_pattern(target):
    """Return the regular expression for an object name, or ``None`` without a name.

    Case, blanks, ``_`` and ``-`` do not matter; numbers must be complete:
    ``NGC 246`` fits ``ngc_246_SK``, ``M1`` does not fit ``M101``.
    """
    parts = re.findall(r'[^\W\d_]+|\d+', target or '')
    if not parts:
        return None
    end = r'(?!\d)' if parts[-1].isdigit() else r'(?![^\W\d_])'
    return re.compile(r'(?<![^\W_])' + r'[\s_-]*'.join(map(re.escape, parts)) + end, re.I)


def describe_folder(path, target):
    """Read object and mosaic panel from the folder names of a path.

    Parameters
    ----------
    path : str
        Folder relative to the root of the lights share.
    target : str or None
        Object name of the block.

    Returns
    -------
    NightFolder
        The panel is ``None`` if no folder name contains a clear number.
    """
    pattern = _target_pattern(target)
    names = path.split('/')[1:]  # ohne Hauptordner
    panel = None
    for name in reversed(names):
        # Objektname vorher entfernen: "C/2023 P1" ist kein Panel
        match = _PANEL.search(pattern.sub(' ', name) if pattern else name)
        if match and int(match[1] or match[2]):
            panel = int(match[1] or match[2])
            break
    return NightFolder(path, bool(pattern and any(pattern.search(name) for name in names)), panel)


def _walk(root, pattern, pool):
    """Find the folders of a night without SEARCH: read the folders one by one."""
    app = current_app._get_current_object()

    def read(path):
        """Unterordner lesen; eigener App-Kontext, weil es in einem anderen Thread läuft."""
        with app.app_context():
            return [f'{path}/{name}' for name in list_folder(path).folders]

    found, level = [], [root]
    for _ in range(SEARCH_LEVELS):
        children = [path for paths in pool.map(read, level) for path in paths]
        found += [path for path in children if pattern.search(path.rsplit('/', 1)[-1])]
        level = [path for path in children if path not in found]
    return found


def _search(root, texts, app):
    """Run ``search_folders`` in a thread; ``None`` if SEARCH is not possible."""
    with app.app_context():
        try:
            return search_folders(root, texts)
        except LightsStorageError as exc:
            log.info('SEARCH in „%s“ nicht möglich, lese die Ordner einzeln: %s', root, exc)
            return None


def find_night_folders(night, telescope, target):
    """Find the folders of a night in the root folders of a telescope.

    Parameters
    ----------
    night : datetime.date
        Date of the evening.
    telescope : Telescope or None
        Telescope of the block; if no root folder belongs to it, all are searched.
    target : str or None
        Object name of the block.

    Returns
    -------
    list of NightFolder
        Folders with the object name first. Folders inside another hit and hidden
        folders are left out.

    Raises
    ------
    LightsStorageError
        If the folders cannot be read.
    """
    roots = list_folder('').folders  # nur vorhandene und freigegebene (LIGHTS_ROOT_FOLDERS)
    roots = [root for root in roots if telescope and telescope_in_path(telescope, root)] or roots
    texts, pattern = date_texts(night), _date_pattern(night)
    app = current_app._get_current_object()
    paths = set()
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(lambda root: _search(root, texts, app), roots))
        for root, result in zip(roots, results):
            paths.update(_walk(root, pattern, pool) if result is None else result)
    hits = set()
    for path in sorted(paths):
        names = path.split('/')
        if any(name.startswith('.') for name in names) or not pattern.search(names[-1]):
            continue
        if not any('/'.join(names[:end]) in hits for end in range(1, len(names))):
            hits.add(path)
    folders = [describe_folder(path, target) for path in hits]
    return sorted(folders, key=lambda folder: (not folder.has_target, folder.path.casefold()))
