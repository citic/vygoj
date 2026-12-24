// The button that copies the text of a field, e.g. the password of a section or the public link of
// a résumé: an icon button with the name of what it copies, and in data-done, that it was copied

// Milliseconds that the button says that the text was copied
const COPIED_TIME = 2000;

/**
 * Copy the text of the field to the clipboard, and say so in the button for a moment. If the
 * browser refuses (e.g. in an http:// address), the text is selected for the user to copy it
 * @param {HTMLInputElement} field
 * @param {HTMLButtonElement} button
 */
export default async function copyField(field, button) {
  const label = button.getAttribute('aria-label');
  const show = (icon, text) => {
    button.textContent = icon;
    button.setAttribute('aria-label', text);
    button.title = text;
  };
  try {
    await navigator.clipboard.writeText(field.value);
    show('check', button.dataset.done);
    setTimeout(() => show('content_copy', label), COPIED_TIME);
  } catch {
    field.focus();
    field.select();
  }
}
