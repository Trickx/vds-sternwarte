"""Ordner mit Light-Frames auf der Nextcloud lesen (WebDAV, ohne Mount).

Die App fragt die Nextcloud direkt per WebDAV (PROPFIND, Depth 1) ab.
Neben der Python-Standardbibliothek ist nur defusedxml nötig (sicheres XML-Parsing).
Die App bzw. der Container muss die Nextcloud über HTTPS erreichen können.

Konfiguration (config.json oder Umgebungsvariablen mit Präfix FLASK_):

    LIGHTS_WEBDAV_URL       z. B. https://nextcloud.example/remote.php/dav/
                            files/<benutzer>/<ordner>/
                            oder ein lokaler Ordner, z. B. file:///data/lights/
                            (dann ohne WebDAV, direkt aus dem Dateisystem;
                            USER/PASSWORD werden nicht verwendet)
    LIGHTS_WEBDAV_USER      Nextcloud-Benutzer
    LIGHTS_WEBDAV_PASSWORD  Nextcloud-App-Passwort (nur Leserechte)
    LIGHTS_CACHE_SECONDS    Gültigkeit eines Ordnerinhalts im Cache in Sekunden (Standard 3600)
    LIGHTS_CACHE_MAX_ENTRIES  Höchstzahl der Ordner im Cache (Standard 500)
    LIGHTS_ROOT_FOLDERS     Liste der Ordner im Wurzelordner, die angezeigt und
                            gespeichert werden dürfen, z. B. ["Astro-Aufnahmen12Zoll_2026"];
                            leer oder nicht gesetzt: alle Ordner
    LIGHTS_BROWSE_URL       Anfang der Links zur Nextcloud-Dateiansicht, z. B.
                            https://nextcloud.example/apps/files/?dir=/<ordner>/;
                            leer: Lights-Pfade ohne Link

Meldungen des Caches gehen an den Logger webapp.lights_cache; sein Level kommt aus
LOG_LEVEL bzw. LOG_LEVELS (siehe webapp/logging_setup.py), z. B.
LOG_LEVELS = {"webapp.lights_cache": "DEBUG"}:

    DEBUG   zusätzlich jeder Zugriff (Treffer bzw. neu geladen)
    INFO    Cache-Größe nach jedem neu geladenen Ordner und
            Verdrängen wegen LIGHTS_CACHE_MAX_ENTRIES
    ERROR   nur fehlgeschlagene Zugriffe auf die Nextcloud

Der Cache liegt im Speicher des App-Prozesses. Abgelaufene Einträge werden beim
Speichern eines neuen Eintrags entfernt; bei Überlauf fallen die ältesten heraus.

Pfade sind immer relativ zum Wurzelordner der WebDAV-URL, so wie sie in
ObservationRequestPosition.lights_path gespeichert werden, z. B.
"Astro-Aufnahmen12Zoll_2026/NGC246_SK/2026-10-22/LIGHT".
Somit lassen sich die Pfade bei einem Umzug weiter verwenden,
solange die Struktur nicht verändert wird.
"""

import base64
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, replace
from xml.sax.saxutils import escape  # nosec B406: nur Text maskieren, kein XML lesen

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError
from defusedxml.ElementTree import fromstring as safe_fromstring
from flask import current_app

# TODO: Zu klären ob auch XIFS gezählt werden sollen.
FITS_EXT = ('.fits', '.fit', '.fts')
DEFAULT_CACHE_SECONDS = 3600
DEFAULT_CACHE_MAX_ENTRIES = 500
TIMEOUT_SECONDS = 10
# file: lokaler Ordner (os.scandir), http/https: WebDAV (PROPFIND)
ALLOWED_SCHEMES = ('https', 'http', 'file')

# nc:contained-file-count: Anzahl Dateien direkt im Unterordner (nicht rekursiv)
PROPFIND_BODY = (
    b'<?xml version="1.0" encoding="utf-8"?>'
    b'<d:propfind xmlns:d="DAV:" xmlns:nc="http://nextcloud.org/ns">'
    b'<d:prop><d:resourcetype/><nc:contained-file-count/></d:prop></d:propfind>'
)
DAV = '{DAV:}'
NC = '{http://nextcloud.org/ns}'

# Schlüssel -> (Zeitpunkt time.monotonic(), FolderListing); Einfügereihenfolge = Alter
_cache = {}
_cache_lock = threading.Lock()

# Fester Name statt __name__, damit LOG_LEVELS-Einträge auch nach einem Umzug des Moduls gelten
_cache_log = logging.getLogger('webapp.lights_cache')


class LightsStorageError(Exception):
    """Ordner kann nicht gelesen werden; die Meldung ist für Benutzer gedacht."""


@dataclass
class FolderListing:
    """Inhalt eines Ordners: Unterordner und Dateizahlen."""

    path: str
    folders: list = field(default_factory=list)
    # Dateien je Unterordner (alle Dateitypen); fehlt, wenn die Nextcloud keine Zahl liefert
    folder_files: dict = field(default_factory=dict)
    fits_names: list = field(default_factory=list)  # Namen der FITS-Dateien direkt im Ordner
    other_count: int = 0

    @property
    def fits_count(self):
        """Anzahl der FITS-Dateien direkt im Ordner."""
        return len(self.fits_names)


def browse_url(path):
    """Link zu einem Lights-Ordner in der Nextcloud-Dateiansicht.

    Parameters
    ----------
    path : str or None
        Ordner relativ zum Wurzelordner, wie in ``lights_path`` gespeichert.

    Returns
    -------
    str or None
        ``LIGHTS_BROWSE_URL`` mit angehängtem, URL-kodiertem Pfad; None ohne Pfad
        oder ohne Einstellung. Ein fehlender Schrägstrich am Ende der Einstellung
        wird ergänzt.
    """
    base = current_app.config.get('LIGHTS_BROWSE_URL')
    if not path or not base:
        return None
    if not base.endswith('/'):
        base += '/'
    return base + urllib.parse.quote(path.lstrip('/'))


def normalize_path(path):
    """Relativen Pfad bereinigen; '..' ist nicht erlaubt."""
    parts = []
    for part in (path or '').replace('\\', '/').split('/'):
        part = part.strip()
        if part in ('', '.'):
            continue
        if part == '..':
            raise LightsStorageError('Ungültiger Pfad.')
        parts.append(part)
    return '/'.join(parts)


def root_folders():
    """Freigegebene Ordner im Wurzelordner (LIGHTS_ROOT_FOLDERS); leer heißt: alle.

    Wird bei jedem Aufruf aus der Konfiguration gelesen. Eine Liste oder ein
    Text mit Kommas als Trennzeichen (z. B. aus einer Umgebungsvariablen).
    """
    value = current_app.config.get('LIGHTS_ROOT_FOLDERS') or []
    if isinstance(value, str):
        value = value.split(',')
    return [name.strip() for name in value if name and name.strip()]


def check_root_folder(path):
    """LightsStorageError, wenn ein bereinigter Pfad nicht in einem freigegebenen Ordner liegt.

    Der Wurzelordner selbst (leerer Pfad) ist immer erlaubt; ohne LIGHTS_ROOT_FOLDERS
    sind alle Pfade erlaubt.
    """
    allowed = root_folders()
    if allowed and path and path.split('/')[0] not in allowed:
        raise LightsStorageError(f'Der Ordner „{path.split("/")[0]}“ ist nicht freigegeben.')


def telescope_in_path(telescope, path):
    """Return whether the root folder of a lights path belongs to a telescope.

    The numbers in the names are compared (aperture), e.g. ``TS 12" Newton-Astrograph``
    with ``Astro-Aufnahmen12Zoll_2026`` or ``Takahashi Epsilon 160ED`` with
    ``AstroAufnahmenTak160ED_2026``. This is only a check, the telescope is
    always the one of the request.

    Parameters
    ----------
    telescope : Telescope
        Telescope of the block.
    path : str
        Folder relative to the root of the lights share.

    Returns
    -------
    bool
        ``False`` also if the name of the telescope contains no number.
    """
    root = normalize_path(path).split('/')[0]
    return bool(set(re.findall(r'\d+', telescope.name)) & set(re.findall(r'\d+', root)))


def _only_root_folders(listing):
    """Im Wurzelordner nur die freigegebenen Ordner zeigen; Kopie, der Cache bleibt unverändert."""
    allowed = root_folders()
    if not allowed or listing.path:
        return listing
    return replace(listing, folders=[name for name in listing.folders if name in allowed])


def list_folder(path=''):
    """Unterordner und FITS-Dateien eines Ordners liefern.

    Mit LIGHTS_ROOT_FOLDERS zeigt der Wurzelordner nur die freigegebenen Ordner,
    und andere Pfade werden abgelehnt.
    """
    path = normalize_path(path)
    check_root_folder(path)
    config = current_app.config
    url = config.get('LIGHTS_WEBDAV_URL')
    if not url:
        raise LightsStorageError(
            'Der Zugriff auf die Lights ist nicht eingerichtet (LIGHTS_WEBDAV_URL fehlt).')

    ttl, max_entries = _cache_limits()

    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise LightsStorageError(
            f'LIGHTS_WEBDAV_URL hat das nicht unterstützte Schema „{scheme}“ '
            f'(erlaubt: {", ".join(ALLOWED_SCHEMES)}).')

    key = (scheme, url, path)
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < ttl:
        _cache_log.debug('Treffer /%s', path)
        return _only_root_folders(cached[1])
    try:
        if scheme == 'file':
            listing = _list_local(url, path)
        else:
            listing = _list_webdav(
                url, config.get('LIGHTS_WEBDAV_USER'), config.get('LIGHTS_WEBDAV_PASSWORD'), path)
    except LightsStorageError as exc:
        _cache_log.error('Laden von /%s fehlgeschlagen: %s', path, exc)
        raise
    evicted = _store(key, listing, ttl, max_entries)
    _cache_log.debug('neu geladen /%s', path)
    if evicted:
        _cache_log.info('Obergrenze von %d Einträgen erreicht, '
                        '%d ältere Einträge verdrängt', max_entries, evicted)
    log_cache_stats()  # Größe ändert sich nur hier, nicht bei Treffern
    return _only_root_folders(listing)


def _store(key, listing, ttl, max_entries):
    """Eintrag speichern; abgelaufene entfernen, bei Überlauf die ältesten verdrängen.

    Gibt die Zahl der wegen Überlauf verdrängten (noch gültigen) Einträge zurück.
    """
    now = time.monotonic()
    evicted = 0
    with _cache_lock:
        for old_key, (stamp, _) in list(_cache.items()):
            if now - stamp >= ttl:
                del _cache[old_key]
        _cache.pop(key, None)  # neu einfügen, damit der Eintrag als jüngster ans Ende kommt
        _cache[key] = (now, listing)
        while len(_cache) > max(max_entries, 0):
            del _cache[next(iter(_cache))]
            evicted += 1
    return evicted


def cache_stats():
    """Anzahl Einträge, geschätzten Speicherbedarf in Bytes und Alter des ältesten Eintrags (s)."""
    with _cache_lock:
        entries = dict(_cache)
    now = time.monotonic()
    oldest = max((now - stamp for stamp, _ in entries.values()), default=0.0)
    return len(entries), _deep_size(entries), oldest


def _cache_limits():
    """Gültigkeit (s) und Höchstzahl der Einträge aus der Konfiguration (LIGHTS_CACHE_*)."""
    config = current_app.config
    return (int(config.get('LIGHTS_CACHE_SECONDS', DEFAULT_CACHE_SECONDS)),
            int(config.get('LIGHTS_CACHE_MAX_ENTRIES', DEFAULT_CACHE_MAX_ENTRIES)))


def log_cache_stats():
    """Größe des Caches auf INFO loggen; ohne Rechenaufwand, wenn der Logger INFO nicht ausgibt."""
    if not _cache_log.isEnabledFor(logging.INFO):
        return
    count, size, oldest = cache_stats()
    ttl, max_entries = _cache_limits()
    _cache_log.info('%d/%d Einträge, %.1f KB, ältester Eintrag %.0f/%d s',
                    count, max_entries, size / 1024, oldest, ttl)


def _deep_size(obj, seen=None):
    """Speicherbedarf eines Objekts samt Inhalt (rekursiv, jedes Objekt nur einmal)."""
    seen = set() if seen is None else seen
    if id(obj) in seen:
        return 0
    seen.add(id(obj))
    size = sys.getsizeof(obj)
    if isinstance(obj, dict):
        size += sum(_deep_size(k, seen) + _deep_size(v, seen) for k, v in obj.items())
    elif isinstance(obj, (list, tuple, set)):
        size += sum(_deep_size(item, seen) for item in obj)
    elif hasattr(obj, '__dict__'):
        size += _deep_size(vars(obj), seen)
    return size


def _classify(listing, name, is_dir):
    """Eintrag als Unterordner, FITS- oder sonstige Datei zählen."""
    if name.startswith('.'):
        return  # versteckte Dateien und macOS-AppleDouble (._*)
    if is_dir:
        listing.folders.append(name)
    elif name.lower().endswith(FITS_EXT):
        listing.fits_names.append(name)
    else:
        listing.other_count += 1


def _finish(listing):
    """Unterordner alphabetisch sortieren (ohne Groß-/Kleinschreibung)."""
    listing.folders.sort(key=str.casefold)
    return listing


def _folder_url(base_url, path):
    """WebDAV-URL eines relativen Ordnerpfads, Teile URL-kodiert."""
    base = base_url.rstrip('/') + '/'
    if not path:
        return base
    return base + '/'.join(urllib.parse.quote(part) for part in path.split('/')) + '/'


def _list_webdav(base_url, user, password, path):
    """Ordner per PROPFIND (Depth 1) abfragen; HTTP-Fehler als LightsStorageError."""
    url = _folder_url(base_url, path)
    return parse_propfind(_webdav_request(url, 'PROPFIND', PROPFIND_BODY, user, password, path), url, path)


def _webdav_request(url, method, data, user, password, path):
    """Send a WebDAV request and return the body of the answer.

    Parameters
    ----------
    url : str
        Address of the request, only http or https.
    method : str
        ``PROPFIND`` or ``SEARCH``.
    data : bytes
        XML body.
    user, password : str or None
        Login; without user the request is sent without authentication.
    path : str
        Folder relative to the root of the share, only for messages.

    Returns
    -------
    bytes
        Body of the answer.

    Raises
    ------
    LightsStorageError
        If the server cannot be reached or reports an error.
    """
    headers = {'Depth': '1', 'Content-Type': 'application/xml; charset=utf-8'}
    if user:
        token = base64.b64encode(f'{user}:{password or ""}'.encode()).decode()
        headers['Authorization'] = f'Basic {token}'
    if urllib.parse.urlsplit(url).scheme.lower() not in ('https', 'http'):
        raise LightsStorageError('WebDAV ist nur über http:// oder https:// möglich.')
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        # B310 unterdrückt: Schema ist direkt darüber auf http/https beschränkt
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # nosec B310
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise LightsStorageError('Die Nextcloud lehnt die Zugangsdaten ab.') from None
        if exc.code == 404:
            raise LightsStorageError(f'Ordner „{path or "/"}“ nicht gefunden.') from None
        raise LightsStorageError(f'Die Nextcloud meldet Fehler {exc.code}.') from None
    except (urllib.error.URLError, TimeoutError) as exc:
        reason = getattr(exc, 'reason', exc)
        raise LightsStorageError(f'Die Nextcloud ist nicht erreichbar ({reason}).') from None


def search_folders(root, texts):
    """Find the folders below a root folder whose name contains one of the texts (WebDAV SEARCH).

    One request for all levels; the result is not cached.

    Parameters
    ----------
    root : str
        Root folder of the share, e.g. ``Astro-Aufnahmen12Zoll_2026``.
    texts : iterable of str
        Texts to look for in the folder names.

    Returns
    -------
    list of str
        Paths relative to the root of the share.

    Raises
    ------
    LightsStorageError
        If the storage has no SEARCH (``file://`` or no Nextcloud address) or
        the request fails.
    """
    root = normalize_path(root)
    check_root_folder(root)
    config = current_app.config
    parts = urllib.parse.urlsplit(config.get('LIGHTS_WEBDAV_URL') or '')
    dav, found, share = parts.path.partition('/dav/files/')
    if parts.scheme.lower() not in ('https', 'http') or not found or not root:
        raise LightsStorageError('Die Suche ist hier nicht möglich.')
    scope = '/files/' + urllib.parse.unquote(share).strip('/') + '/' + root
    likes = ''.join('<d:like><d:prop><d:displayname/></d:prop>'
                    f'<d:literal>%{escape(text)}%</d:literal></d:like>' for text in texts)
    body = ('<?xml version="1.0" encoding="utf-8"?>'
            '<d:searchrequest xmlns:d="DAV:"><d:basicsearch>'
            '<d:select><d:prop><d:resourcetype/></d:prop></d:select>'
            f'<d:from><d:scope><d:href>{escape(scope)}</d:href><d:depth>infinity</d:depth></d:scope></d:from>'
            f'<d:where><d:and><d:is-collection/><d:or>{likes}</d:or></d:and></d:where>'
            '<d:orderby/></d:basicsearch></d:searchrequest>').encode()
    answer = _webdav_request(f'{parts.scheme}://{parts.netloc}{dav}/dav/', 'SEARCH', body,
                             config.get('LIGHTS_WEBDAV_USER'), config.get('LIGHTS_WEBDAV_PASSWORD'), root)
    try:
        tree = safe_fromstring(answer)
    except (ParseError, DefusedXmlException):
        raise LightsStorageError('Unerwartete Antwort der Nextcloud.') from None
    base = urllib.parse.unquote(parts.path).rstrip('/') + '/'
    paths = []
    for response in tree.iter(f'{DAV}response'):
        href = urllib.parse.unquote(urllib.parse.urlsplit(response.findtext(f'{DAV}href') or '').path)
        if href.startswith(base) and response.find(f'.//{DAV}resourcetype/{DAV}collection') is not None:
            paths.append(href[len(base):].strip('/'))
    return paths


def _list_local(base_url, path):
    """Lokalen Ordner (LIGHTS_WEBDAV_URL = file:///...) direkt im Dateisystem lesen."""
    root = os.path.realpath(urllib.request.url2pathname(urllib.parse.urlsplit(base_url).path))
    folder = os.path.realpath(os.path.join(root, *path.split('/'))) if path else root
    # Symlinks dürfen nicht aus dem Wurzelordner herausführen
    if not _inside(root, folder):
        raise LightsStorageError('Ungültiger Pfad.')
    listing = FolderListing(path=path)
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_symlink() and not _inside(root, entry.path):
                    continue  # Symlink aus dem Wurzelordner heraus: nicht anzeigen
                is_dir = entry.is_dir()
                _classify(listing, entry.name, is_dir)
                if is_dir and not entry.name.startswith('.'):
                    count = _count_files(entry.path)
                    if count is not None:
                        listing.folder_files[entry.name] = count
    except (FileNotFoundError, NotADirectoryError):
        raise LightsStorageError(f'Ordner „{path or "/"}“ nicht gefunden.') from None
    except PermissionError:
        raise LightsStorageError(f'Kein Zugriff auf Ordner „{path or "/"}“.') from None
    except OSError as exc:
        raise LightsStorageError(f'Ordner „{path or "/"}“ nicht lesbar ({exc.strerror}).') from None
    return _finish(listing)


def _inside(root, path):
    """True, wenn path (nach Auflösen von Symlinks) im Wurzelordner root liegt."""
    return os.path.commonpath([root, os.path.realpath(path)]) == root


def _count_files(folder):
    """Anzahl Dateien direkt im Ordner (nicht rekursiv) wie nc:contained-file-count; None bei Fehler."""
    try:
        with os.scandir(folder) as entries:
            return sum(1 for entry in entries if entry.is_file())
    except OSError:
        return None


def parse_propfind(body, folder_url, path=''):
    """Multistatus-Antwort eines PROPFIND (Depth 1) auswerten."""
    try:
        # defusedxml lehnt Entity-Expansion und externe Entities ab (B314)
        root = safe_fromstring(body)
    except (ParseError, DefusedXmlException):
        raise LightsStorageError('Unerwartete Antwort der Nextcloud.') from None

    own = urllib.parse.unquote(urllib.parse.urlsplit(folder_url).path).rstrip('/')
    listing = FolderListing(path=path)
    for response in root.iter(f'{DAV}response'):
        href = response.findtext(f'{DAV}href') or ''
        href_path = urllib.parse.unquote(urllib.parse.urlsplit(href).path).rstrip('/')
        if href_path == own:
            continue  # der abgefragte Ordner selbst
        name = href_path.rsplit('/', 1)[-1]
        is_dir = response.find(f'.//{DAV}resourcetype/{DAV}collection') is not None
        _classify(listing, name, is_dir)
        count = response.findtext(f'.//{NC}contained-file-count')
        if is_dir and count and count.isdigit():
            listing.folder_files[name] = int(count)
    return _finish(listing)
