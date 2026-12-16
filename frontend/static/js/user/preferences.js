// Preview the color scheme and the font as soon as the user chooses them (in preferences); Save
// stores them
const root = document.documentElement;
document.querySelector('.user_preferences form')?.addEventListener('change', ({ target }) => {
  if (target.name === 'font') {
    root.dataset.font = target.value;
  } else if (target.name === 'color_scheme' && target.value === 'default') {
    delete root.dataset.colorScheme;
  } else if (target.name === 'color_scheme') {
    root.dataset.colorScheme = target.value;
  }
});

// The buttons that end sessions ask first, with the text of their data-confirm
document.getElementById('session_form')?.addEventListener('submit', (event) => {
  const text = event.submitter?.dataset.confirm;
  // eslint-disable-next-line no-alert -- a native dialog is enough to confirm a rare action
  if (text && !window.confirm(text)) {
    event.preventDefault();
  }
});

// The trust of this computer is saved as soon as its checkbox changes, so its button is only for
// browsers without scripts
const saveTrust = document.getElementById('save_trust');
if (saveTrust) {
  saveTrust.hidden = true;
  document.getElementById('trusted').addEventListener('change', () => {
    saveTrust.form.requestSubmit(saveTrust);
  });
}

// The times of the sessions come in UTC, and are shown in the time of the browser
document.querySelectorAll('.user_preferences .sessions time').forEach((time) => {
  const date = new Date(time.dateTime);
  if (!Number.isNaN(date.getTime())) {
    time.textContent = date.toLocaleString(root.lang, { dateStyle: 'medium', timeStyle: 'short' });
  }
});
