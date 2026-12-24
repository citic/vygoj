import '../components/tab-control.js';
import ProgressTable from './progress-table.js';

// Page of a section for its professor (section.html): the progress of its students in the
// exercises and in the concepts of the course, and in the tasks of the other components of its
// assessment scheme, each one in a table, the form of the section (Settings), and the form of its
// assessment schemes (Assessment), each one in a tab. The tab of the URL is selected
// (#exercises, #concepts, #others, #settings, e.g. from the Edit icon of the home page, or
// #assessment), or else the one that the server selected (the tab of a form after it was sent),
// and the URL keeps the tab that the professor chooses, so a reload shows it. The forms
// themselves are set up by section.js and assessment.js. The buttons of the other sections, below
// the header of the course, open their pages in the same tab. The update of the section to the last
// version of its course, which cannot be undone from the page, asks first, as the home page does

const tabControl = document.querySelector('.section_page .section_tabs');

// Selects the tab of the fragment of the URL, also of something inside it (#assistants)
function selectFragment() {
  tabControl.showTarget(window.location.hash.slice(1));
}

// Writes the selected tab in the URL
function keepTab({ target, currentTarget }) {
  // The change events of the fields of the panels bubble to the tab control too
  if (target === currentTarget) {
    window.history.replaceState(null, '', `#${tabControl.panelOf(tabControl.selectedIndex).id}`);
  }
}

if (tabControl) {
  selectFragment();
  window.addEventListener('hashchange', selectFragment);
  tabControl.addEventListener('change', keepTab);
}

// The page of a section without the tab of the fragment shows the one that its server selects. The
// handler only completes the link, so the browser also opens it in another tab or window
document.querySelectorAll('.section_page .section_choice .section a').forEach((link) => {
  link.addEventListener('click', () => { link.hash = window.location.hash; });
});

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
