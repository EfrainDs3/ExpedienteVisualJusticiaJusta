'use strict';

const sectionLinks = document.querySelectorAll('[data-case-index] a');

function updateCaseIndex() {
  let hash = window.location.hash || '#ficha';
  if (hash.startsWith('#bloque-')) hash = '#audiencia';
  for (const link of sectionLinks) {
    if (link.hash === hash) link.setAttribute('aria-current', 'location');
    else link.removeAttribute('aria-current');
  }
}

window.addEventListener('hashchange', updateCaseIndex);
updateCaseIndex();
