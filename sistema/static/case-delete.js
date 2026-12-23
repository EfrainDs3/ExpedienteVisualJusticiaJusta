'use strict';

const deleteDialog = document.querySelector('[data-case-delete-dialog]');
if (deleteDialog && typeof deleteDialog.showModal === 'function') {
  const form = deleteDialog.querySelector('[data-delete-form]');
  const title = deleteDialog.querySelector('[data-delete-title]');
  const reference = deleteDialog.querySelector('[data-delete-reference]');
  const cancel = deleteDialog.querySelector('[data-delete-cancel]');
  let opener;

  for (const link of document.querySelectorAll('[data-case-delete]')) {
    link.addEventListener('click', event => {
      if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      opener = link;
      form.action = link.href;
      form.elements.revision.value = link.dataset.revision;
      title.textContent = link.dataset.caseTitle;
      reference.textContent = link.dataset.caseReference;
      deleteDialog.showModal();
      cancel.focus();
    });
  }
  cancel.addEventListener('click', () => deleteDialog.close());
  deleteDialog.addEventListener('close', () => opener?.focus());
}
