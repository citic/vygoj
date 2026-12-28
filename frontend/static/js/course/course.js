import '../components/tab-control.js';
import ConceptTable, { localTime } from '../concept-table.js';
import ContentsTable, { opensElsewhere } from './contents-table.js';

// The page of a course: the table of its contents (ContentsTable of contents-table.js), with the
// progress of the logged user, whose rows scroll to the last problem or to the material that the
// user comes from, and the versions of the course that its professor chooses. A course whose
// concept map has concepts, or whose section has components of tasks in its assessment scheme,
// shows its contents in the Exercises tab, the Concepts tab has the concepts of the map with the
// assessments of the user, read only (ConceptTable of concept-table.js), and the Others tab the
// grades of the user in the tasks of those components (task_macros.html), with their dates in the
// time zone of the browser. A section without a repo has no contents nor tabs, only those tasks
class CourseManager {
  // The contents of the course, ContentsTable
  static contents;

  static main() {
    const table = document.querySelector('.course .contents');
    if (!table) {
      return;
    }
    const contents = new ContentsTable(table);
    CourseManager.contents = contents;
    // A search shows its first rows, not the last problem, which it may hide, and another version
    // of the course the rows that the professor was seeing
    const position = CourseManager.takePosition();
    if (position === null && contents.terms().length === 0) {
      contents.scrollToMaterial();
    }
    CourseManager.setupVersions();
    if (position !== null) {
      window.scrollTo({ top: position, behavior: 'instant' });
    }
  }

  // The professor chooses what the page shows, the course as the last pull of a repo left it, or
  // one of its sections, with the links below the header of the course, or the one of the header of
  // the deadlines, which always opens the dates of the section. The page keeps the search and its
  // position, so they compare the same rows
  static setupVersions() {
    document.querySelectorAll('.course :is(.section_choice, th.deadline) a').forEach((link) => {
      link.addEventListener('click', (event) => {
        if (link.closest('th')) {
          window.localStorage.setItem(CourseManager.contents.key('dates'), 'section');
        }
        if (opensElsewhere(event)) {
          return;
        }
        event.preventDefault();
        const url = CourseManager.contents.searchUrl();
        const chosen = new URL(link.href).searchParams;
        ['section', 'repo'].forEach((name) => {
          if (chosen.has(name)) {
            url.searchParams.set(name, chosen.get(name));
          } else {
            url.searchParams.delete(name);
          }
        });
        window.sessionStorage.setItem(CourseManager.contents.key('position'), window.scrollY);
        window.location.assign(url);
      });
    });
  }

  // The position of the page before the professor chose another version of the course, in pixels,
  // or null. It is used once, so a reload shows the page as always
  static takePosition() {
    const key = CourseManager.contents.key('position');
    const position = Number.parseFloat(window.sessionStorage.getItem(key));
    window.sessionStorage.removeItem(key);
    return Number.isFinite(position) ? position : null;
  }

  // Selects the tab of the fragment of the URL (#concepts, #others, or a concept,
  // #concept=<code>), or else Exercises, the first one, whose fragments are the problems and pages
  // to scroll to (scrollToMaterial()), also when the fragment changes. The URL keeps the tab that
  // the user chooses, without a fragment for Exercises, so a reload shows it. Without concepts nor
  // components of tasks, the page has no tabs
  static setupTabs() {
    const tabControl = document.querySelector('.course tab-control');
    if (!tabControl) {
      return;
    }
    const showTab = () => {
      const hash = window.location.hash.slice(1);
      if (!tabControl.selectPanel(hash.startsWith('concept=') ? 'concepts' : hash)) {
        tabControl.selectedIndex = 0;
      }
    };
    showTab();
    window.addEventListener('hashchange', showTab);
    tabControl.addEventListener('change', ({ target }) => {
      if (target === tabControl) {
        const index = tabControl.selectedIndex;
        const url = new URL(window.location.href);
        url.hash = index > 0 ? tabControl.panelOf(index).id : '';
        window.history.replaceState(null, '', url);
      }
    });
    const conceptTable = document.getElementById('concept_table');
    if (conceptTable) {
      // eslint-disable-next-line no-new -- the table listens to its rows and its search
      new ConceptTable(conceptTable);
    }
  }

  static showLocalTimes() {
    document.querySelectorAll('.course_tasks time[datetime]').forEach((time) => {
      time.textContent = localTime(time.dateTime);
    });
  }
}

// The tabs start at once, so the one of the URL shows before the images of the page load
CourseManager.setupTabs();
CourseManager.showLocalTimes();
// The translations that this module waits for may arrive after the page has loaded
if (document.readyState === 'complete') {
  CourseManager.main();
} else {
  window.addEventListener('load', CourseManager.main);
}
