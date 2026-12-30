import '../components/tab-control.js';
import { applyScheme } from '../color-scheme.js';
import copyField from '../copy-field.js';
import AvatarEditor from './avatar-editor.js';
import UnsavedForms from './unsaved-forms.js';
import './resume-form.js';

// Preview the color scheme and the font as soon as the user chooses them (in preferences); Save
// stores them
const root = document.documentElement;
document.querySelector('#settings form')?.addEventListener('change', ({ target }) => {
  if (target.name === 'font') {
    root.dataset.font = target.value;
  } else if (target.name === 'color_scheme') {
    applyScheme(target.value);
  }
});

// The public link of the résumé, if any, with a button that copies it
const link = document.getElementById('resume_link');
if (link) {
  const copyButton = document.querySelector('.copy_link');
  copyButton.hidden = false;
  copyButton.addEventListener('click', () => copyField(link, copyButton));
}

// The times of the sessions come in UTC, and are shown in the time of the browser
document.querySelectorAll('.user_preferences .sessions time').forEach((time) => {
  const date = new Date(time.dateTime);
  if (!Number.isNaN(date.getTime())) {
    time.textContent = date.toLocaleString(root.lang, { dateStyle: 'medium', timeStyle: 'short' });
  }
});

// The tabs of the preferences: Settings and Résumé. The fragment of the URL selects one (#resume),
// also the one of something inside it (#sharing), and keeps the one that the user chooses, so a
// reload shows it
const tabs = document.querySelector('.preference_tabs');
if (tabs) {
  tabs.followFragment();
  const settingsForm = document.getElementById('settings_form');
  const unsavedForms = new UnsavedForms(
    [settingsForm, document.getElementById('resume_form')],
    tabs.dataset.unsaved,
  );
  unsavedForms.start();
  // The menu of the header saves the color scheme by itself, so the form takes it
  document.querySelector('.site_header .color_scheme').addEventListener('change', ({ target }) => {
    unsavedForms.updateSaved(settingsForm, () => {
      settingsForm.elements.color_scheme.value = target.value;
    });
  });
}

// The photo of the user, only in the preferences: the login form loads this script too
const photo = document.querySelector('.user_preferences .photo');
if (photo) {
  new AvatarEditor(photo).start();
}
