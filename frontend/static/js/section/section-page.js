import '../components/tab-control.js';
import ProgressTable from './progress-table.js';

// Page of a section for its professor (section.html): the progress of its students in the
// activities and in the concepts of the course, each one in a table, and the form of the section,
// each one in a tab. The tab of the URL is selected (#activities, #concepts, or #settings, e.g. the
// Edit icon of the home page opens #settings), or else the one that the server selected (Settings
// after the form was sent), and the URL keeps the tab that the professor chooses, so a reload
// shows it. The form itself is set up by section.js. The update of the section to the last
// version of its course, which cannot be undone from the page, asks first, as the home page does

const tabControl = document.querySelector('.section_page tab-control');

// Selects the tab of the panel with the id, if the page has it
function selectTab(id) {
  const index = tabControl.panels.findIndex((panel) => panel.id === id);
  if (index >= 0) {
    tabControl.selectedIndex = index;
  }
}

if (tabControl) {
  selectTab(window.location.hash.slice(1));
  window.addEventListener('hashchange', () => selectTab(window.location.hash.slice(1)));
  tabControl.addEventListener('change', ({ target }) => {
    if (target === tabControl) {
      const { id } = tabControl.panelOf(tabControl.selectedIndex);
      window.history.replaceState(null, '', `#${id}`);
    }
  });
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
