'use strict';

const tools = document.querySelector('[data-reading-tools]');
const reading = document.querySelector('[data-reading-size]');
const [smaller, larger] = tools.querySelectorAll('[data-font-step]');
let size = 0;

for (const button of [smaller, larger]) {
  button.addEventListener('click', () => {
    size = Math.max(-1, Math.min(3, size + Number(button.dataset.fontStep)));
    reading.dataset.readingSize = size;
    smaller.disabled = size === -1;
    larger.disabled = size === 3;
  });
}
tools.querySelector('[data-print]').addEventListener('click', () => window.print());
tools.hidden = false;
