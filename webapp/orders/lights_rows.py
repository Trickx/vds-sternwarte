"""Aufnahmezeilen einer Rückmeldung aus den Dateinamen eines Lights-Ordners.

Filter, Belichtungszeit und Nacht stehen in den NINA-Dateinamen, z. B.
``NGC 3199_L-eNh_2026-05-06_21-54-07_180.00_0031.fits`` oder
``T-14.90c_G100_O100_2024-07-07_05-35-31_180.00_Triband RGB_0035.fits``.
Gelesen werden nur Ordnerinhalte (``lights_storage.list_folder``), keine
FITS-Header. Geschrieben wird nichts.
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from webapp.orders.lights_search import describe_folder
from webapp.orders.lights_storage import LightsStorageError, list_folder, normalize_path

# So viele Ebenen unter dem gewählten Ordner werden gelesen (z. B. Nacht/LIGHT oder Nacht/LIGHT/B)
MAX_LEVELS = 2
# Höchstzahl gelesener Ordner je Aufruf: ein Nachtordner hat meist nur "LIGHT";
# die Grenze verhindert, dass ein ganzes Archiv durchsucht wird
MAX_FOLDERS = 20
# Ordner ohne Lights einer Beobachtung: Kalibrierung, Vorschau, SharpCap, Aussortiertes
SKIP_FOLDERS = {'DARK', 'DARKS', 'FLAT', 'FLATS', 'BIAS', 'OFFSET', 'DARKFLAT', 'FLATDARK',
                'SNAPSHOT', 'CAPTURE', 'AUTOSAVE', 'REJECTED'}
# Teile von Dateinamen (zwischen "_"), die nicht zu Lights gehören: Aussortiertes, Live-Stacks,
# Kalibrierung. Nur als eigener Teil: "Dark Shark Nebula" ist ein Objekt.
SKIP_FILES = {'BAD', 'STACK', 'DARK', 'FLAT', 'BIAS', 'SNAPSHOT'}

_TIMESTAMP = re.compile(r'(\d{4}-\d{2}-\d{2})_(\d{2}-\d{2}-\d{2})')
_EXPOSURE = re.compile(r'\d+\.\d+')
# Teile des Dateinamens, die kein Filter sind: Zahlen, Binning, Temperatur, Gain, Offset
_NOT_A_FILTER = re.compile(r'-?[\d.]+|\d+x\d+|LIGHT|T-?[\d.]+c?.*|G\d+|O\d*|s', re.I)

# Schreibweisen von Filtern (Dateiname und Filterset) -> gemeinsamer Schlüssel; der erste
# Treffer gilt. "SiII" (SII) und "OII" (OIII) sind Tippfehler in NINA-Profilen; "Clear" ist
# der L-Filter.
_FILTER_KEYS = (
    ('dual', re.compile(r'alp-?t|dual', re.I)),
    ('lenhance', re.compile(r'l-?enh', re.I)),
    ('triband', re.compile(r'tri-?band', re.I)),
    ('ha', re.compile(r'h-?a(lpha)?\b', re.I)),
    ('oiii', re.compile(r'oiii?\b', re.I)),
    ('sii', re.compile(r'si?ii\b', re.I)),
    ('l', re.compile(r'l(-?\d)?$|lum|(\w+ )?clear$', re.I)),
    ('r', re.compile(r'r$', re.I)),
    ('g', re.compile(r'g$', re.I)),
    ('b', re.compile(r'b$', re.I)),
)


@dataclass
class LightsRow:
    """One suggested exposure row: lights with the same filter and exposure time."""
    filter_name: Optional[str]          # Filter laut Dateiname, None wenn nicht erkannt
    exposure_time: Optional[int]        # Sekunden, None wenn nicht erkannt
    count: int
    filterset: Optional[object] = None  # passendes Filterset des Teleskops


@dataclass
class LightsSummary:
    """Result of ``summarize_lights``."""
    path: str
    rows: list = field(default_factory=list)
    nights: list = field(default_factory=list)  # Daten der Abende, aufsteigend
    skipped: int = 0                            # aussortierte Dateien (SKIP_FILES)
    other_nights: int = 0                       # Lights anderer Nächte, nicht gezählt
    unreadable: list = field(default_factory=list)  # Dateinamen ohne lesbaren Zeitpunkt
    deeper: bool = False                        # es gibt Ordner unter MAX_LEVELS
    panel: Optional[int] = None                 # Mosaik-Panel laut Ordnername


def filter_key(name):
    """Return the common key of a filter name, or ``None`` if the filter is unknown."""
    text = (name or '').strip()
    return next((key for key, pattern in _FILTER_KEYS if pattern.match(text)), None)


def parse_light_name(name):
    """Read night, filter and exposure time from a NINA file name.

    Parameters
    ----------
    name : str
        File name without folder.

    Returns
    -------
    night : datetime.date or None
        Date of the evening; times before noon belong to the evening before.
    filter_name : str or None
        Filter as written in the name.
    exposure_time : int or None
        Exposure time in full seconds, at least 1.
    """
    stem = name.rsplit('.', 1)[0]
    night = before = None
    match = _TIMESTAMP.search(stem)
    if match:
        try:
            taken = datetime.strptime(' '.join(match.groups()), '%Y-%m-%d %H-%M-%S')
            night = (taken - timedelta(hours=12)).date()
        except ValueError:
            pass  # kein gültiger Zeitpunkt: Nacht unbekannt
        before = stem[:match.start()].rstrip('_').split('_')[-1]
        stem = stem[match.end():].lstrip('_-')
    parts = [part for part in stem.split('_') if part][:-1]  # letzter Teil: Bildnummer
    exposure = next((float(part) for part in parts if _EXPOSURE.fullmatch(part)), None)
    filter_name = next((part for part in parts if not _NOT_A_FILTER.fullmatch(part)), None)
    if filter_name is None and filter_key(before):
        filter_name = before  # Filter vor dem Zeitstempel; nur bekannte, sonst ist es der Objektname
    return night, filter_name, max(round(exposure), 1) if exposure else None


def _light_names(path):
    """Return the names of all FITS files in a folder and ``MAX_LEVELS`` levels below.

    Returns
    -------
    names : list of str
        File names without folder.
    deeper : bool
        Whether there are folders below the last level that were not read.

    Raises
    ------
    LightsStorageError
        If a folder cannot be read or there are more than ``MAX_FOLDERS``.
    """
    names, folders, deeper = [], [(path, 0)], False
    for folder, level in folders:  # wächst während der Schleife um die Unterordner
        listing = list_folder(folder)
        names += listing.fits_names
        subfolders = [(f'{folder}/{sub}', level + 1)
                      for sub in listing.folders if sub.upper() not in SKIP_FOLDERS]
        if level == MAX_LEVELS:
            deeper = deeper or bool(subfolders)
            continue
        folders += subfolders
        if len(folders) > MAX_FOLDERS:
            raise LightsStorageError(
                'Der Ordner hat zu viele Unterordner. Bitte den Ordner einer Nacht wählen.')
    return names, deeper


def _is_skipped(name):
    """Return whether a part of the file name marks it as rejected or calibration."""
    return any(part.upper() in SKIP_FILES for part in name.rsplit('.', 1)[0].split('_'))


def match_filterset(filter_name, filtersets):
    """Return the filter set for a filter name, or ``None`` if none or several fit.

    Sets of several filters never fit, the lights have only one filter.
    """
    filtersets = [f for f in filtersets if (f.quantity or 1) == 1]
    exact = [f for f in filtersets if f.name.casefold() == (filter_name or '').casefold()]
    key = filter_key(filter_name)
    found = exact or [f for f in filtersets if key and filter_key(f.name) == key]
    return found[0] if len(found) == 1 else None


def summarize_lights(path, filtersets, night=None, target=None):
    """Count the lights of a folder by filter and exposure time.

    Parameters
    ----------
    path : str
        Folder relative to the root of the lights share.
    filtersets : list of Filterset
        Filter sets of the telescope; the rows follow their order.
    night : datetime.date, optional
        Count only the lights of this evening; without it those of all nights.
    target : str, optional
        Object name of the block, to tell it from a panel in the folder name.

    Returns
    -------
    LightsSummary
        Rows without matching filter set come last.

    Raises
    ------
    LightsStorageError
        If no folder is given, it cannot be read or has too many subfolders.
    """
    path = normalize_path(path)
    if not path:
        raise LightsStorageError('Bitte zuerst einen Lights-Ordner auswählen.')
    names, deeper = _light_names(path)
    lights = [name for name in names if not _is_skipped(name)]
    parsed = [parse_light_name(name) for name in lights]
    unreadable = [name for name, light in zip(lights, parsed) if light[0] is None]
    parsed = [light for light in parsed if light[0]]
    counted = [light for light in parsed if night is None or light[0] == night]
    rows = [
        LightsRow(filter_name, exposure_time, count, match_filterset(filter_name, filtersets))
        for (filter_name, exposure_time), count
        in Counter((filter_name, exposure) for _, filter_name, exposure in counted).items()
    ]
    order = {f.id: index for index, f in enumerate(filtersets)}
    rows.sort(key=lambda row: (order[row.filterset.id] if row.filterset else len(order),
                               row.filter_name or '', row.exposure_time or 0))
    return LightsSummary(path=path, rows=rows, nights=sorted({light[0] for light in parsed}),
                         skipped=len(names) - len(lights), other_nights=len(parsed) - len(counted),
                         unreadable=unreadable, deeper=deeper, panel=describe_folder(path, target).panel)
