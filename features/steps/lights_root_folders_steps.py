# lights_root_folders_steps.py
# Schritte für die freigegebenen Lights-Ordner (LIGHTS_ROOT_FOLDERS): lokaler Ordner als
# "Nextcloud" (file://), Abfrage der Ordnerauswahl über den Test-Client.

import re
import tempfile
from pathlib import Path

from behave import given, when, then

from webapp.orders.lights_storage import LightsStorageError, check_root_folder, normalize_path


@given(u'the lights share contains the folders:')
def lights_share_with_folders(context):
    """Lokalen Ordner mit den Unterordnern der Tabelle (Spalte path) als Lights-Quelle einrichten.

    Ein neuer temporärer Ordner je Szenario, damit der Cache in lights_storage keine
    alten Inhalte liefert; Konfiguration und Ordner werden nach dem Szenario entfernt.
    """
    share = tempfile.TemporaryDirectory()
    context.add_cleanup(share.cleanup)
    for row in context.table:
        Path(share.name, *row['path'].split('/')).mkdir(parents=True)
    config = context._flask_app.config
    old = {key: config.get(key) for key in ('LIGHTS_WEBDAV_URL', 'LIGHTS_ROOT_FOLDERS')}
    context.add_cleanup(config.update, old)
    config['LIGHTS_WEBDAV_URL'] = Path(share.name).as_uri() + '/'
    config['LIGHTS_ROOT_FOLDERS'] = []


@given(u'only the lights folders "{names}" are released')
def release_root_folders(context, names):
    """LIGHTS_ROOT_FOLDERS bis zum Ende des Szenarios setzen; mehrere Namen durch Komma getrennt."""
    config = context._flask_app.config
    context.add_cleanup(config.__setitem__, 'LIGHTS_ROOT_FOLDERS', config.get('LIGHTS_ROOT_FOLDERS'))
    config['LIGHTS_ROOT_FOLDERS'] = [name.strip() for name in names.split(',')]


@when(u'I log in with the test client as "{email}" with password "{password}"')
def client_login(context, email, password):
    """Mit dem Test-Client anmelden (ohne Browser)."""
    response = context.client.post('/login', data={'email': email, 'password': password})
    assert response.status_code == 302, response.status_code


@when(u'I open the lights folder "{path}" with the test client')
def open_lights_folder(context, path):
    """Ordnerauswahl (htmx-Fragment) für einen Pfad abrufen; "/" ist der Wurzelordner."""
    response = context.client.get('/feedback/lights_folders',
                                  query_string={'path': '' if path == '/' else path})
    assert response.status_code == 200, response.status_code
    context.lights_html = response.get_data(as_text=True)


@then(u'the lights folder list shows exactly "{names}"')
def folder_list_shows(context, names):
    """Die Liste der Unterordner enthält genau diese Namen (Komma-getrennt, in dieser Reihenfolge)."""
    shown = re.findall(r'<i class="bi bi-folder me-2"></i>([^<]+)</span>', context.lights_html)
    expected = [name.strip() for name in names.split(',')]
    assert shown == expected, f'angezeigt: {shown!r}'


@then(u'the lights folder view shows the error "{text}"')
def folder_view_error(context, text):
    """Die Ordnerauswahl zeigt statt der Liste einen Hinweis mit dem Text."""
    assert 'alert-warning' in context.lights_html and text in context.lights_html, context.lights_html


@then(u'the lights path "{path}" may be saved')
def path_may_be_saved(context, path):
    """Die Prüfung beim Speichern einer Rückmeldung lässt den Pfad zu."""
    check_root_folder(normalize_path(path))


@then(u'the lights path "" may be saved')
def empty_path_may_be_saved(context):
    """Eine Zeile ohne Lights-Ordner ist erlaubt."""
    check_root_folder(normalize_path(''))


@then(u'the lights path "{path}" may not be saved')
def path_may_not_be_saved(context, path):
    """Die Prüfung beim Speichern einer Rückmeldung lehnt den Pfad ab."""
    try:
        check_root_folder(normalize_path(path))
    except LightsStorageError:
        return
    raise AssertionError(f'{path!r} wurde nicht abgelehnt')
