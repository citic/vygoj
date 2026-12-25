import setExpanded from './fieldset-toggles.js';

/**
 * Set up the field of a file with a table (table_file of macros.html), e.g. the users that an
 * administrator imports or the students of a section: its fieldset also takes a file dropped on it,
 * and expands to show it, and the button that sends its form is enabled when a file is chosen, or
 * when the text field that may replace it, if any, has a text. The disabled state is set here, so
 * the form works without scripts
 * @param {HTMLInputElement} input
 * @param {HTMLTextAreaElement|null} text
 */
export default function setupTableFile(input, text = null) {
  const button = input.form.querySelector('button[type="submit"]');
  const enable = () => {
    button.disabled = input.files.length === 0 && !text?.value.trim();
  };
  const dropZone = input.closest('fieldset');
  dropZone.addEventListener('dragover', (event) => {
    // A text dragged to the text field goes there
    if (event.dataTransfer.types.includes('Files')) {
      event.preventDefault();
    }
  });
  dropZone.addEventListener('drop', (event) => {
    if (event.dataTransfer.files.length > 0) {
      event.preventDefault();
      input.files = event.dataTransfer.files;
      setExpanded(dropZone, true);
      enable();
    }
  });
  input.addEventListener('change', enable);
  text?.addEventListener('input', enable);
  enable();
}
