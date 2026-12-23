'use strict';

for (const picker of document.querySelectorAll('[data-pdf-picker]')) {
  const input = picker.querySelector('input');
  const name = picker.querySelector('[data-pdf-name]');
  const placeholder = name.textContent;

  input.addEventListener('input', () => {
    const files = Array.from(input.files);
    name.textContent = files.length > 1 ? `${files.length} PDFs seleccionados` : files[0]?.name || placeholder;
    if (files.length) name.title = files.map(file => file.name).join('\n');
    else name.removeAttribute('title');
  });
}
