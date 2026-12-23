'use strict';

const driveScope = 'https://www.googleapis.com/auth/drive.file';
const drivePdfType = 'application/pdf';
const drivePdfLimit = 20 * 1024 * 1024;
const driveBatchLimit = 64 * 1024 * 1024;

async function driveRequest(url, headers, signal) {
  const response = await fetch(url, { headers, signal, credentials: 'omit', cache: 'no-store', redirect: 'error' });
  if (response.ok) return response;
  if (response.status === 401) throw new Error('Vuelve a abrir Google Drive para renovar el acceso.');
  if (response.status === 403 || response.status === 404) {
    throw new Error('Google Drive no permitió leer ese archivo. Revisa los permisos o elige otro PDF.');
  }
  throw new Error('Google Drive no pudo entregar el archivo. Inténtalo de nuevo.');
}

async function readDrivePdf(selection, token, remaining, signal) {
  const id = selection[google.picker.Document.ID];
  if (typeof id !== 'string' || !/^[A-Za-z0-9_-]+$/.test(id)) throw new Error('Google Drive no identificó un PDF válido.');
  const url = new URL(`https://www.googleapis.com/drive/v3/files/${encodeURIComponent(id)}`);
  url.searchParams.set('supportsAllDrives', 'true');
  url.searchParams.set('fields', 'name,mimeType,size,capabilities(canDownload)');
  const headers = { Authorization: `Bearer ${token}` };
  if (typeof selection.resourceKey === 'string' && /^[A-Za-z0-9_-]+$/.test(selection.resourceKey)) {
    headers['X-Goog-Drive-Resource-Keys'] = `${id}/${selection.resourceKey}`;
  }
  const metadata = await (await driveRequest(url, headers, signal)).json();
  if (metadata.mimeType !== drivePdfType || !metadata.name) throw new Error('Selecciona un archivo PDF en Google Drive.');
  if (!metadata.capabilities?.canDownload) throw new Error('La cuenta de Google no tiene permiso para importar ese PDF.');
  if (Number(metadata.size) > drivePdfLimit) throw new Error('Cada PDF puede tener hasta 20 MiB.');
  if (Number(metadata.size) > remaining) throw new Error('La carga de PDFs puede tener hasta 64 MiB en total.');

  url.searchParams.delete('fields');
  url.searchParams.set('alt', 'media');
  const response = await driveRequest(url, headers, signal);
  const reader = response.body.getReader();
  const limit = Math.min(drivePdfLimit, remaining);
  const chunks = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      throw new Error('El PDF supera el tamaño disponible para esta carga.');
    }
    chunks.push(value);
  }
  const name = /\.pdf$/i.test(metadata.name) ? metadata.name : `${metadata.name}.pdf`;
  const file = new File(chunks, name, { type: drivePdfType });
  if (await file.slice(0, 5).text() !== '%PDF-') throw new Error('El archivo seleccionado no contiene un PDF válido.');
  return file;
}

function connectDrivePicker(control) {
  const input = control.closest('.pdf-sources').querySelector('input[type="file"]');
  const button = control.querySelector('button');
  const status = control.querySelector('[role="status"]');
  const limit = input.multiple ? 4 : 1;
  let revision = 0;
  let initialRevision = 0;

  function report(message, error = false) {
    status.textContent = message;
    status.toggleAttribute('data-error', error);
  }

  function finish(message, error = false) {
    button.disabled = false;
    report(message, error);
  }

  input.addEventListener('change', event => {
    revision += 1;
    if (event.isTrusted) report('');
  });

  async function acceptSelection(data, token) {
    const action = data[google.picker.Response.ACTION];
    if (action === google.picker.Action.CANCEL) {
      finish('');
      return;
    }
    if (action === 'error') {
      finish('No se pudo abrir el selector de Google Drive. Revisa su configuración e inténtalo de nuevo.', true);
      return;
    }
    if (action !== google.picker.Action.PICKED) return;
    const selected = data[google.picker.Response.DOCUMENTS] || [];
    if (!selected.length || selected.length > limit) {
      finish(input.multiple ? 'Selecciona hasta cuatro PDFs.' : 'Selecciona un solo PDF.', true);
      return;
    }

    report('Trayendo los PDFs al formulario…');
    try {
      const selection = new DataTransfer();
      const signal = AbortSignal.timeout(60_000);
      let remaining = driveBatchLimit;
      for (const document of selected) {
        const file = await readDrivePdf(document, token, remaining, signal);
        remaining -= file.size;
        selection.items.add(file);
      }
      if (revision !== initialRevision) {
        finish('Se conservó la selección más reciente del formulario.');
        return;
      }
      input.files = selection.files;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
      finish(input.multiple ? 'Pulsa Cargar PDFs para guardarlos.' : 'Revisa los datos y pulsa Crear expediente para guardar el PDF.');
    } catch (error) {
      finish(error.name === 'TimeoutError' ? 'La transferencia tardó demasiado. Inténtalo de nuevo.' :
        error.message || 'No se pudo importar el PDF.', true);
    }
  }

  if (!window.gapi?.load || !window.google?.accounts?.oauth2) {
    report('No se pudo cargar Google Drive. Recarga la página para volver a intentarlo.', true);
    return;
  }

  const client = google.accounts.oauth2.initTokenClient({
    client_id: control.dataset.clientId,
    scope: driveScope,
    error_callback: error => finish(error.type === 'popup_failed_to_open'
      ? 'Permite que el navegador abra la ventana de Google Drive.' : 'Se cerró la autorización de Google.'),
    callback: response => {
      if (response.error || !response.access_token || !google.accounts.oauth2.hasGrantedAllScopes(response, driveScope)) {
        finish('Autoriza los archivos seleccionados en Google Drive para continuar.', true);
        return;
      }
      try {
        const token = response.access_token;
        const view = new google.picker.DocsView(google.picker.ViewId.DOCS)
          .setMode(google.picker.DocsViewMode.LIST).setIncludeFolders(true).setMimeTypes(drivePdfType);
        const sharedDrives = new google.picker.DocsView(google.picker.ViewId.DOCS)
          .setMode(google.picker.DocsViewMode.LIST).setIncludeFolders(true).setMimeTypes(drivePdfType).setEnableDrives(true);
        const picker = new google.picker.PickerBuilder()
          .addView(view).addView(sharedDrives).setSelectableMimeTypes(drivePdfType).setMaxItems(limit)
          .setLocale('es').setOrigin(window.location.origin).setAppId(control.dataset.projectNumber)
          .setDeveloperKey(control.dataset.apiKey).setOAuthToken(token)
          .setCallback(data => acceptSelection(data, token));
        if (input.multiple) picker.enableFeature(google.picker.Feature.MULTISELECT_ENABLED);
        picker.build().setVisible(true);
      } catch {
        finish('No se pudo abrir el selector de Google Drive. Revisa su configuración.', true);
      }
    },
  });

  const unavailable = () => report('No se pudo cargar Google Drive. Recarga la página para volver a intentarlo.', true);
  gapi.load('picker', { callback: () => finish(''), onerror: unavailable, ontimeout: unavailable, timeout: 10_000 });
  button.addEventListener('click', () => {
    initialRevision = revision;
    button.disabled = true;
    report('Abriendo Google Drive…');
    try {
      client.requestAccessToken({ prompt: '' });
    } catch {
      finish('Google no pudo iniciar la autorización. Revisa la configuración de la aplicación.', true);
    }
  });
}

for (const control of document.querySelectorAll('[data-drive-picker]')) connectDrivePicker(control);
