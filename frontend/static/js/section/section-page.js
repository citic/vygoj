import '../components/tab-control.js';
import ProgressTable from './progress-table.js';

// Page of a section for its professor (section.html): the progress of its students in the
// activities and in the concepts of the course, and in the tasks of the other components of its
// assessment scheme, each one in a table, and its settings, each one in a tab, with the form of
// the section (General) and the form of its assessment scheme (Assessment) in two tabs of the
// settings. The tab of the URL is selected (#activities, #concepts, #others, #settings, e.g. from
// the Edit icon of the home page, #general, or #assessment, which select the Settings tab too),
// or else the one that the server selected (the tab of a form after it was sent), and the URL
// keeps the tab that the professor chooses, so a reload shows it. The forms themselves are set up
// by section.js and assessment.js. The update of the section to the last version of its course,
// which cannot be undone from the page, asks first, as the home page does

const tabControl = document.querySelector('.section_page .section_tabs');
const settingsTabs = document.querySelector('.section_page .settings_tabs');

// Selects the tab of the fragment of the URL: a tab of the page, or a tab of its settings, which
// selects the Settings tab too
function selectFragment() {
  const id = window.location.hash.slice(1);
  if (settingsTabs?.selectPanel(id)) {
    tabControl.selectPanel('settings');
  } else {
    tabControl.selectPanel(id);
  }
}

// Returns the id of the panel of the selected tab of the tab control
function selectedPanel(control) {
  return control.panelOf(control.selectedIndex).id;
}

// Writes the selected tab in the URL: the one of the settings while they are selected
function keepTab({ target, currentTarget }) {
  // The change events of the fields of the panels bubble to the tab controls too
  if (target === currentTarget) {
    const id = selectedPanel(tabControl);
    const panel = id === 'settings' && settingsTabs ? selectedPanel(settingsTabs) : id;
    window.history.replaceState(null, '', `#${panel}`);
  }
}

if (tabControl) {
  selectFragment();
  window.addEventListener('hashchange', selectFragment);
  tabControl.addEventListener('change', keepTab);
  settingsTabs?.addEventListener('change', keepTab);
}

const update = document.querySelector('.section_page form.update');
update?.addEventListener('submit', (event) => {
  // eslint-disable-next-line no-alert -- a native dialog is enough for a rare action
  if (!window.confirm(update.dataset.confirm)) {
    event.preventDefault();
  }
});

document.querySelectorAll('.section_page .progress_table').forEach((table) => {
  new ProgressTable(table).start();
});
