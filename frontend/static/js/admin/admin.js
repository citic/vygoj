import setupTableFile from '../table-file.js';

// Pages of the administration. Actions that change or delete data ask for confirmation first:
// forms with the text of their data-confirm attribute, and forms whose chosen option (e.g. the
// status of a user) has a data-confirm attribute and differs from the option they came with

/**
 * Return the text to confirm before sending the form, or null if it needs no confirmation
 * @param {HTMLFormElement} form
 * @returns {string|null}
 */
function confirmationOf(form) {
  if (form.dataset.confirm) {
    return form.dataset.confirm;
  }
  const changed = [...form.querySelectorAll('input[type="radio"][data-confirm]')]
    .find((input) => input.checked && !input.defaultChecked);
  return changed ? changed.dataset.confirm : null;
}

// Listened in the document, so the forms of the rows that a search brings ask too (site.js)
document.addEventListener('submit', (event) => {
  const form = event.target;
  const text = form.method === 'post' ? confirmationOf(form) : null;
  // eslint-disable-next-line no-alert -- a native dialog is enough for a rare admin action
  if (text && !window.confirm(text)) {
    event.preventDefault();
  }
});

// The files with the users, the academic units, or the courses of a study plan to import
document.querySelectorAll('.table_file input[type="file"]').forEach((input) => {
  setupTableFile(input);
});
