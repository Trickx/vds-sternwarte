/* ===================== Aufnahmezeilen aus den Lights ausfüllen (Rückmeldung) ===================== */
// Der Knopf .lights-fill eines Blocks lädt vom Server eine Vorschau der Aufnahmezeilen aus dem
// gewählten Lights-Ordner (_lights_rows.html). "Übernehmen" ersetzt damit die Aufnahmezeilen des
// Blocks. Gespeichert wird erst mit dem Formular.
// Braucht edit-pos.js (deepCloneRow, renumberRowsInAllBlocks).
(function () {
  const element = document.getElementById('lights-fill-modal');
  const body = document.getElementById('lights-fill-body');
  const apply = document.getElementById('lights-fill-apply');
  if (!element || !body || !apply) return;
  let block = null;   // Block, für den die Vorschau geladen wurde
  let request = 0;    // laufende Nummer: Antworten älterer Anfragen verwerfen

  // Vorschau anzeigen; Übernehmen nur mit gefundenen Zeilen
  function show(html) {
    body.innerHTML = html;
    apply.disabled = !body.querySelector('.lights-row');
  }

  // Vorschau zu Teleskop und Ordner des Blocks und zur Nacht der Rückmeldung laden
  function load(path) {
    const current = ++request;
    const url = new URL(element.dataset.url, window.location.href);
    url.searchParams.set('telescope_id', block.querySelector('.telescope_box').value);
    url.searchParams.set('night', element.dataset.night);
    url.searchParams.set('path', path);
    show('<div class="text-muted">Lese Lights …</div>');
    fetch(url, { credentials: 'same-origin' })
      .then(r => r.ok ? r.text() : Promise.reject(new Error(r.status)))
      .then(html => { if (current === request) show(html); })
      .catch(() => {
        if (current === request) show('<div class="alert alert-danger">Die Lights konnten nicht gelesen werden.</div>');
      });
  }

  // Filterset wählen; fehlt es in der Auswahl (nach Teleskopwechsel z. B. "Kein Filterset"), ergänzen
  function selectFilterset(select, id, name) {
    if (![...select.options].some(option => option.value === id)) select.add(new Option(name, id));
    select.value = id;
  }

  // Zeilen des Blocks durch die der Vorschau ersetzen. Vorlage ist die erste Zeile: Mosaik,
  // Koordinaten, Gain usw. bleiben erhalten.
  function applyRows() {
    const sources = [...body.querySelectorAll('.lights-row')];
    if (!sources.length) return;
    const tbody = block.querySelector('tbody.rows-body');
    const template = tbody.querySelector('tr.pos-row');
    const rows = sources.map(source => {
      const row = deepCloneRow(template);
      const id = source.dataset.filtersetId;
      selectFilterset(row.querySelector('.filterset_box'), id,
                      id === '0' ? 'Kein Filterset' : source.cells[1].textContent);
      row.querySelector('[name$="-exposure_count"]').value = source.dataset.count;
      row.querySelector('[name$="-exposure_time"]').value = source.dataset.exposureTime;
      return row;
    });
    tbody.replaceChildren(...rows);
    const input = block.querySelector('.lights_path_input');
    input.value = input.title = body.querySelector('.lights-folder').dataset.path;
    renumberRowsInAllBlocks();
    bootstrap.Modal.getOrCreateInstance(element).hide();
  }

  document.addEventListener('click', e => {
    const button = e.target.closest('.lights-fill');
    if (!button) return;
    block = button.closest('.position-block');
    load(block.querySelector('.lights_path_input').value.trim());
    bootstrap.Modal.getOrCreateInstance(element).show();
  });
  apply.addEventListener('click', applyRows);
})();
