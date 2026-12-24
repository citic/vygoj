import '../components/tab-control.js';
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
  } else if (target.name === 'color_scheme' && target.value === 'default') {
    delete root.dataset.colorScheme;
  } else if (target.name === 'color_scheme') {
    root.dataset.colorScheme = target.value;
  }
});

// The buttons that end sessions, and the ones that change or disable the public link of the résumé,
// ask first, with the text of their data-confirm. The former are in the fieldset of the sessions of
// the preferences, but belong to their own form (their form attribute)
document.querySelectorAll('#session_form, #link_form').forEach((form) => {
  form.addEventListener('submit', (event) => {
    const text = event.submitter?.dataset.confirm;
    // eslint-disable-next-line no-alert -- a native dialog is enough to confirm a rare action
    if (text && !window.confirm(text)) {
      event.preventDefault();
    }
  });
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
// also the one of something inside it (#public_link), and keeps the one that the user chooses, so a
// reload shows it
const tabs = document.querySelector('.preference_tabs');
if (tabs) {
  const showTab = () => {
    const target = document.getElementById(window.location.hash.slice(1));
    const panel = target?.closest('.preference_tabs > [role="tabpanel"]');
    if (panel) {
      tabs.selectPanel(panel.id);
    }
    if (panel && panel !== target) {
      // The browser could not scroll to it while its tab was hidden
      target.scrollIntoView();
    }
  };
  showTab();
  window.addEventListener('hashchange', showTab);
  tabs.addEventListener('change', ({ target }) => {
    // The change events of the fields of the panels bubble to the tabs too
    if (target === tabs) {
      window.history.replaceState(null, '', `#${tabs.panelOf(tabs.selectedIndex).id}`);
    }
  });
  new UnsavedForms(tabs.querySelectorAll('#settings_form, #resume_form, #link_form'), tabs.dataset.unsaved)
    .start();
}

// The photo of the user, only in the preferences: the login form loads this script too
const photo = document.querySelector('.user_preferences .photo');
if (photo) {
  new AvatarEditor(photo).start();
}
