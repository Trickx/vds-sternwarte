/* ===================== Aufnahmezeilen aus den Lights ausfüllen (Rückmeldung) ===================== */
// Der Knopf .lights-fill eines Blocks lädt eine Vorschau vom Server (_lights_rows.html): mit
// Lights-Ordner direkt aus diesem, sonst sucht der Server die Ordner der Nacht und lässt bei
// mehreren auswählen. "Übernehmen" ersetzt die Aufnahmezeilen des Blocks; jeder weitere Ordner
// kommt in eine Kopie des Blocks. Gespeichert wird erst mit dem Formular.
// Braucht edit-pos.js (insertBlockCopy, deepCloneRow, renumberRowsInAllBlocks).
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

  // Vorschau zu Teleskop, Objekt und Nacht des Blocks laden; ohne Ordner wird gesucht
  function load(paths) {
    const current = ++request;
    const url = new URL(element.dataset.url, window.location.href);
    url.searchParams.set('telescope_id', block.querySelector('.telescope_box').value);
    url.searchParams.set('target', block.querySelector('.target_input').value);
    url.searchParams.set('night', element.dataset.night);
    paths.forEach(path => url.searchParams.append('path', path));
    show(`<div class="text-muted">${paths.length ? 'Lese Lights …' : 'Suche die Ordner der Nacht …'}</div>`);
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

  // Zeilen eines Blocks durch die eines Ordners ersetzen. Vorlage ist die erste Zeile: Mosaik,
  // Koordinaten, Gain usw. bleiben erhalten; eine Panelnummer aus dem Ordnernamen wird eingetragen.
  function fillBlock(target, folder) {
    const tbody = target.querySelector('tbody.rows-body');
    const template = tbody.querySelector('tr.pos-row');
    const rows = [...folder.querySelectorAll('.lights-row')].map(source => {
      const row = deepCloneRow(template);
      const id = source.dataset.filtersetId;
      selectFilterset(row.querySelector('.filterset_box'), id,
                      id === '0' ? 'Kein Filterset' : source.cells[1].textContent);
      row.querySelector('[name$="-exposure_count"]').value = source.dataset.count;
      row.querySelector('[name$="-exposure_time"]').value = source.dataset.exposureTime;
      const panel = row.querySelector('[name$="-mosaic_panel"]');
      if (panel && folder.dataset.panel) {
        panel.value = folder.dataset.panel;
        row.querySelector('[name$="-mosaic"]').checked = true;
      } else if (panel && target !== block) {
        panel.value = '';  // Kopie eines Blocks: die Panelnummer des ersten Ordners gilt hier nicht
      }
      return row;
    });
    tbody.replaceChildren(...rows);
    const input = target.querySelector('.lights_path_input');
    input.value = input.title = folder.dataset.path;
  }

  // Ersten Ordner in den Block übernehmen, jeden weiteren in eine Kopie dahinter
  function applyFolders() {
    const folders = [...body.querySelectorAll('.lights-folder')].filter(f => f.querySelector('.lights-row'));
    if (!folders.length) return;
    fillBlock(block, folders[0]);
    let last = block;
    folders.slice(1).forEach(folder => {
      last = insertBlockCopy(last);
      fillBlock(last, folder);
    });
    setActive(block);
    renumberRowsInAllBlocks();
    bootstrap.Modal.getOrCreateInstance(element).hide();
  }

  document.addEventListener('click', e => {
    const button = e.target.closest('.lights-fill');
    if (!button) return;
    block = button.closest('.position-block');
    const path = block.querySelector('.lights_path_input').value.trim();
    load(path ? [path] : []);
    bootstrap.Modal.getOrCreateInstance(element).show();
  });
  body.addEventListener('click', e => {
    if (!e.target.closest('.lights-choose')) return;
    const paths = [...body.querySelectorAll('.lights-choice:checked')].map(box => box.value);
    if (paths.length) load(paths);
  });
  apply.addEventListener('click', applyFolders);
})();
