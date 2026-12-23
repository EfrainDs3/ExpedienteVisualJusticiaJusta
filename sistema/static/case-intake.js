'use strict';

const form = document.querySelector('[data-pdf-analysis]');
const fileInput = form.elements.document;
const submit = form.querySelector('button[type="submit"]');
const status = form.querySelector('#intake-status');
const stageCheck = form.querySelector('[data-stage-check]');
const saveError = form.querySelector('[data-save-error]');
const fieldNames = ['reference', 'title', 'summary'];
const suggestions = new Map();
const uploadLimit = 20 * 1024 * 1024;
let analysis;

function report(message, state = '') {
  status.textContent = message;
  status.dataset.state = state;
}

function showStages(evidence) {
  for (const row of stageCheck.querySelectorAll('[data-stage]')) {
    const finding = evidence[row.dataset.stage];
    const badge = row.querySelector('[data-stage-status]');
    badge.textContent = finding ? `Referencia en pág. ${finding.page}` : 'Por verificar';
    badge.classList.toggle('green', Boolean(finding));
  }
  stageCheck.hidden = false;
}

async function responseData(response) {
  if (response.redirected) {
    window.location.assign(response.url);
    throw new Error('Se ha cerrado la sesión. Vuelve a ingresar.');
  }
  if (!response.headers.get('Content-Type')?.includes('application/json')) {
    throw new Error('No se pudo completar la solicitud. Recarga la página e inténtalo de nuevo.');
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'No se pudo completar la solicitud.');
  return data;
}

fileInput.addEventListener('change', async () => {
  analysis?.abort();
  analysis = undefined;
  saveError.hidden = true;
  submit.disabled = false;
  for (const [name, suggested] of suggestions) {
    if (form.elements.namedItem(name).value === suggested) form.elements.namedItem(name).value = '';
  }
  suggestions.clear();
  stageCheck.hidden = true;
  report('');

  const file = fileInput.files[0];
  if (!file) return;
  if (file.size > uploadLimit) {
    fileInput.value = '';
    fileInput.dispatchEvent(new Event('input'));
    report('El PDF puede pesar hasta 20 MiB. Elige otro archivo.', 'error');
    return;
  }

  const controller = new AbortController();
  analysis = controller;
  submit.disabled = true;
  report('Leyendo el PDF. Los documentos escaneados pueden tardar unos segundos.');
  const body = new FormData();
  body.set('csrf', form.elements.csrf.value);
  body.set('document', file);
  try {
    const response = await fetch(form.dataset.pdfAnalysis, {
      method: 'POST', body, signal: controller.signal, headers: { Accept: 'application/json' },
    });
    const data = await responseData(response);
    if (analysis !== controller) return;
    showStages(data.stages);

    for (const name of fieldNames) {
      const field = form.elements.namedItem(name);
      if (!field.value.trim() && data[name]) {
        field.value = data[name];
        suggestions.set(name, data[name]);
      }
    }

    if (!data.reference && !data.summary) {
      report([data.warning, 'No se identificaron datos del expediente. Revisa el título y escribe el número y el resumen.'].filter(Boolean).join(' '), 'error');
      return;
    }
    const messages = [data.warning || (data.ocr ? 'Se leyó texto escaneado con OCR.' : 'PDF leído.')];
    messages.push('Revisa los campos antes de guardar.');
    if (data.sheet_count) messages.push('Al guardar también se completarán los datos encontrados de la ficha judicial.');
    if (data.draft_count) messages.push(`Al guardar se crearán ${data.draft_count} ${data.draft_count === 1 ? 'actuación para revisar' : 'actuaciones para revisar'} en la cronología.`);
    if (!data.reference) messages.push('El número de expediente requiere revisión manual.');
    if (data.filename_title) messages.push('El título se propuso a partir del nombre del archivo.');
    report(messages.join(' '));
  } catch (error) {
    if (analysis === controller) report(error.message || 'No se pudo leer el PDF.', 'error');
  } finally {
    if (analysis === controller) {
      analysis = undefined;
      submit.disabled = false;
    }
  }
});

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (analysis || submit.disabled) return;
  const body = new FormData(form);
  submit.disabled = true;
  fileInput.disabled = true;
  submit.textContent = 'Guardando…';
  saveError.hidden = true;
  try {
    const response = await fetch(form.action, { method: 'POST', body, headers: { Accept: 'application/json' } });
    const data = await responseData(response);
    window.location.assign(data.location);
  } catch (error) {
    saveError.textContent = error.message || 'No se pudo guardar el expediente.';
    saveError.hidden = false;
  } finally {
    submit.disabled = false;
    fileInput.disabled = false;
    submit.textContent = 'Crear expediente';
  }
});
