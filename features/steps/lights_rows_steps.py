# lights_rows_steps.py
# Schritte für "Aus Lights ausfüllen" in der Rückmeldung. Die Lights liegen in einem
# temporären Ordner (LIGHTS_WEBDAV_URL = file:///…).

import re
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path

from behave import given, when, then
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from features.environment import webserver_port
from webapp import db
from webapp.model.db import Filterset, ObservationRequest, Telescope
from webapp.orders.constants import ORDER_STATUS_DOCUMENTED


@given(u'the telescope "{telescope}" also has the filterset "{filterset}"')
def telescope_has_filterset(context, telescope, filterset):
    """Dem Teleskop ein weiteres Filterset geben, nach den vorhandenen einsortiert."""
    tel = Telescope.query.filter_by(name=telescope).one()
    db.session.add(Filterset(name=filterset, telescope_id=tel.id, priority=2, quantity=1))
    db.session.commit()


def _dates(text):
    """NIGHT und MORNING durch die Nacht des Antrags (vorgestern) und den Tag danach ersetzen."""
    night = date.today() - timedelta(days=2)
    return (text.replace('NIGHT', night.isoformat())
            .replace('MORNING', (night + timedelta(days=1)).isoformat()))


@given(u'the lights share has the files:')
def lights_share_has_files(context):
    """Leere Dateien in einem temporären Lights-Ordner anlegen und die App darauf einstellen."""
    root = Path(tempfile.mkdtemp())
    context.add_cleanup(shutil.rmtree, root)
    for row in context.table:
        path = root / _dates(row['file'])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    config = context._flask_app.config
    context.add_cleanup(config.__setitem__, 'LIGHTS_WEBDAV_URL', config.get('LIGHTS_WEBDAV_URL'))
    config['LIGHTS_WEBDAV_URL'] = root.as_uri()


def _preview(context, path, telescope, **query):
    """Vorschau abrufen und den HTML-Text im Kontext ablegen."""
    tel = Telescope.query.filter_by(name=telescope).one()
    response = context.client.get('/feedback/lights_rows',
                                  query_string={'path': path, 'telescope_id': tel.id, **query})
    assert response.status_code == 200, response.status_code
    context.lights_preview = response.get_data(as_text=True)


@when(u'I preview the lights of "{path}" for "{telescope}"')
def preview_lights(context, path, telescope):
    """Vorschau der Aufnahmezeilen eines Ordners abrufen."""
    _preview(context, path, telescope)


@when(u'I preview the lights of "" for "{telescope}"')
def preview_lights_without_folder(context, telescope):
    """Vorschau ohne gewählten Ordner abrufen."""
    _preview(context, '', telescope)


@when(u'I preview the lights of the night in "{path}" for "{telescope}"')
def preview_lights_of_night(context, path, telescope):
    """Vorschau eines Ordners nur für die Nacht des Antrags."""
    _preview(context, _dates(path), telescope, night=_dates('NIGHT'))


@when(u'I search the lights of the night for "{target}" and "{telescope}"')
def search_lights_of_night(context, target, telescope):
    """Vorschau ohne Ordner: die App sucht die Ordner der Nacht."""
    _preview(context, '', telescope, night=_dates('NIGHT'), target=target)


@then(u'the lights preview shows the rows:')
def preview_shows_rows(context):
    """Filter, Filterset, Anzahl und Belichtungszeit aller Zeilen der Vorschau, in dieser Reihenfolge."""
    rows = re.findall(r'<tr class="lights-row.*?</tr>', context.lights_preview, re.S)
    actual = [re.findall(r'<td[^>]*>(.*?)</td>', row) for row in rows]
    expected = [list(row.cells) for row in context.table]
    assert actual == expected, f'Vorschau: {actual}, erwartet: {expected}'


@then(u'the lights preview shows "{text}"')
def preview_shows_text(context, text):
    """Text steht in der Vorschau."""
    visible = ' '.join(re.sub(r'<[^>]+>', ' ', context.lights_preview).split())
    text = _dates(text)
    assert text in visible, f'"{text}" fehlt in: {visible}'


@then(u'the lights preview {result} the telescope message')
def preview_telescope_message(context, result):
    """Hinweis, dass das Teleskop nicht zum Lights-Ordner passt (``shows`` oder ``hides``)."""
    shown = 'nicht gefunden. Bitte den Ordner prüfen' in ' '.join(context.lights_preview.split())
    assert shown == (result == 'shows'), context.lights_preview


def _last_feedback(context):
    """Rückmeldung des zuletzt angelegten Antrags, frisch aus der Datenbank."""
    db.session.expire_all()
    return ObservationRequest.query.filter_by(source_request_id=context.last_order_id).one()


@when(u'I open the feedback of the last Antrag in the browser')
def open_feedback_in_browser(context):
    """Rückmeldeformular öffnen; die Antragsliste legt die offene Rückmeldung vorher an."""
    d = context.driver
    d.get(f'http://localhost:{webserver_port}/orders')
    d.get(f'http://localhost:{webserver_port}/feedback/{_last_feedback(context).id}')
    d.find_element(By.ID, 'positions-root')


@when(u'I fill the first block from the lights folder "{path}" in the browser')
def fill_block_in_browser(context, path):
    """Ordner eintragen, Vorschau öffnen und die Zeilen übernehmen."""
    d = context.driver
    wait = WebDriverWait(d, 10)
    d.find_element(By.CSS_SELECTOR, '.lights_path_input').send_keys(_dates(path))
    d.find_element(By.CSS_SELECTOR, '.lights-fill').click()
    wait.until(EC.element_to_be_clickable((By.ID, 'lights-fill-apply'))).click()
    wait.until(EC.invisibility_of_element_located((By.ID, 'lights-fill-modal')))


@when(u'I fill the first block from the preselected folders of the night in the browser')
def fill_block_from_search_in_browser(context):
    """Ohne Ordner suchen, die vorausgewählten Ordner lesen und übernehmen."""
    d = context.driver
    wait = WebDriverWait(d, 10)
    d.find_element(By.CSS_SELECTOR, '.lights-fill').click()
    wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, '.lights-choose'))).click()
    wait.until(EC.element_to_be_clickable((By.ID, 'lights-fill-apply'))).click()
    wait.until(EC.invisibility_of_element_located((By.ID, 'lights-fill-modal')))


@then(u'the feedback of the last Antrag has the blocks:')
def feedback_has_blocks(context):
    """Block, Panel, Lights-Ordner, Objekt und Belichtungszeit der gespeicherten Zeilen."""
    actual = [[str(p.block_no), str(p.mosaic_panel), p.lights_path, p.target, str(p.exposure_time)]
              for p in _last_feedback(context).positions]
    expected = [[_dates(cell) for cell in row.cells] for row in context.table]
    assert actual == expected, f'Gespeichert: {actual}, erwartet: {expected}'


@when(u'I complete the feedback in the browser')
def complete_feedback_in_browser(context):
    """Richtigkeit bestätigen und die Rückmeldung abschließen."""
    d = context.driver
    for element in (d.find_element(By.ID, 'confirm'),
                    d.find_element(By.CSS_SELECTOR, 'button[name="action"][value="complete"]')):
        d.execute_script('arguments[0].scrollIntoView({block: "center"}); arguments[0].click();', element)
    WebDriverWait(d, 10).until(EC.url_contains('/orders'))


@then(u'the feedback of the last Antrag has the rows:')
def feedback_has_rows(context):
    """Filterset, Anzahl und Belichtungszeit der gespeicherten Zeilen; die Rückmeldung ist abgeschlossen."""
    feedback = _last_feedback(context)
    assert feedback.status == ORDER_STATUS_DOCUMENTED, feedback.status
    actual = [[str(p.filterset.name if p.filterset else None), str(p.exposure_count), str(p.exposure_time)]
              for p in feedback.positions]
    expected = [list(row.cells) for row in context.table]
    assert actual == expected, f'Gespeichert: {actual}, erwartet: {expected}'
