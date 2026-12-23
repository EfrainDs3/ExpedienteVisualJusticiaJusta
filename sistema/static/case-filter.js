'use strict';

const tools = document.querySelector('.case-tools');
if (tools) {
  const search = tools.querySelector('input');
  const filters = tools.querySelectorAll('button');
  const rows = document.querySelectorAll('.case-list-row');
  const normalize = text => text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '');
  const entries = Array.from(rows, row => ({
    row,
    text: normalize(row.querySelector('.eyebrow').textContent + ' ' + row.querySelector('strong').textContent),
  }));

  function update() {
    const role = tools.querySelector('[aria-pressed="true"]').dataset.role;
    const term = normalize(search.value.trim());
    let visible = 0;
    for (const { row, text } of entries) {
      row.hidden = Boolean(role && role !== row.dataset.role) || !text.includes(term);
      if (!row.hidden) visible++;
    }
    document.querySelector('.case-list').hidden = !visible;
    document.querySelector('[data-no-results]').hidden = Boolean(visible);
  }

  for (const filter of filters) {
    filter.addEventListener('click', () => {
      for (const button of filters) button.setAttribute('aria-pressed', String(button === filter));
      update();
    });
  }
  search.addEventListener('input', update);
  tools.hidden = false;
  update();
}
