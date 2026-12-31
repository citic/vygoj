import CurriculumGrid from '../admin/curriculum-grid.js';
import '../components/tab-control.js';
import { searchWords, setupPageFilter } from '../filter.js';
import PagedList from '../paged-list.js';
import StudentSchedule from './student-schedule.js';

// Lists of courses of the home page

// The password of a section that has one stays hidden until the user presses Enroll the first
// time, so the rows stay compact: that click shows the field instead of sending the form. It is
// a click listener, because a required hidden field would stop the form before its submit event
document.querySelectorAll('.courses form.enroll').forEach((form) => {
  const password = form.querySelector('input.password');
  if (!password) {
    return;
  }
  password.hidden = true;
  form.querySelector('button[type="submit"]').addEventListener('click', (event) => {
    if (password.hidden) {
      event.preventDefault();
      password.hidden = false;
      password.focus();
    }
  });
});

// Applies the search of the form to the paged list, which shows the first page of the items that
// contain its words, and says when none does with the empty element
function applySearch(form, list, empty) {
  const words = searchWords(form);
  empty.hidden = list.filter(words) > 0;
  form.querySelector('.clear').hidden = words.length === 0;
}

// Sections of a course with more than a page of them (section_table of macros.html): their search
// keeps the rows that contain every word of it, a page at a time
document.querySelectorAll('.courses .sections:has(> .list_search)').forEach((sections) => {
  const form = sections.querySelector(':scope > .list_search');
  const rows = [...sections.querySelectorAll(':scope > table > tbody > tr')];
  const nav = sections.querySelector(':scope > .list_pages');
  const list = new PagedList(rows, nav, (row) => row.textContent);
  const empty = sections.querySelector(':scope > .empty');
  setupPageFilter(form, () => applySearch(form, list, empty));
  applySearch(form, list, empty);
});

// Key of localStorage with the id of the list of courses that the user chose last
const LIST_KEY = 'home:list';

// The text that the search of the lists looks into: the code, title, description, and authors of
// the course of the item
function courseText(item) {
  const parts = item.querySelectorAll('.course_item > header :is(h3, .description, .instructors)');
  return [...parts].map((part) => part.textContent).join(' ');
}

// The study plans of the user and their lists of courses in the home page, a tab for each one, and
// a search at the right of the tabs of the lists
// that keeps the courses of the selected list that contain every word of it, ignoring case and
// accents, a page at a time. The page has every course of the lists, so it filters them without
// asking the server
class CourseLists {
  constructor(tabControl) {
    // The tabs of the lists and their panels, TabControl
    this.tabControl = tabControl;
    // The search of the lists, HTMLFormElement
    this.form = tabControl.querySelector(':scope > .list_search');
    // The courses of each list that has some, as Map(HTMLElement panel, PagedList)
    this.lists = new Map();
    tabControl.panels.forEach((panel) => {
      const nav = panel.querySelector(':scope > .list_pages');
      if (nav) {
        const items = [...panel.querySelectorAll(':scope > .course_list > li')];
        this.lists.set(panel, new PagedList(items, nav, courseText));
      }
    });
  }

  // Selects the initial list, and applies the search to the selected list while the user types
  // and when they choose another list. The browser may restore the text of the search when the
  // user goes back to the page, so the list starts filtered by it
  start() {
    setupPageFilter(this.form, () => this.filter());
    this.selectInitialList();
    this.tabControl.addEventListener('change', ({ target }) => {
      if (target === this.tabControl) {
        this.remember();
        this.filter();
      }
    });
    window.addEventListener('hashchange', () => {
      this.selectList(window.location.hash.slice(1));
      this.filter();
    });
    this.filter();
  }

  // The panel of the selected list, HTMLElement
  get panel() {
    return this.tabControl.panelOf(this.tabControl.selectedIndex);
  }

  // Selects the list of the URL (e.g. /#taught_courses, after saving a section), or else the
  // one that the user chose last, if the page has it. The server selected the first list with
  // courses
  selectInitialList() {
    if (!this.selectList(window.location.hash.slice(1))) {
      this.selectList(window.localStorage.getItem(LIST_KEY));
    }
  }

  // Selects the list with the id, if the page has it, and returns whether it has it
  selectList(id) {
    const index = this.tabControl.panels.findIndex((panel) => panel.id === id);
    if (index >= 0) {
      this.tabControl.selectedIndex = index;
    }
    return index >= 0;
  }

  // Keeps the list that the user chose, for their next visit, and in the URL, so a reload shows it
  remember() {
    const { id } = this.panel;
    window.localStorage.setItem(LIST_KEY, id);
    window.history.replaceState(null, '', `#${id}`);
  }

  // Applies the search to the selected list. The search shows only for lists with courses
  filter() {
    const list = this.lists.get(this.panel);
    this.form.hidden = !list;
    if (list) {
      applySearch(this.form, list, this.panel.querySelector(':scope > .empty'));
    }
  }
}

const tabControl = document.querySelector('.course_lists tab-control');
if (tabControl) {
  new CourseLists(tabControl).start();
}

// The study plans of the user, whose grids are as the ones of the page of an academic unit
document.querySelectorAll('.student_plan:has(.plan_grid)').forEach((plan) => {
  new CurriculumGrid(plan).setup();
});

// The schedules of the week below them, for the students who took some course
document.querySelectorAll('.student_plan:has(.week_schedule)').forEach((plan) => {
  const schedule = new StudentSchedule(plan);
  schedule.setup();
  schedule.start();
});

// Each section of the home page stays folded or unfolded as the user leaves it, by its id, because
// its title changes with the language of the interface. Sections start unfolded, also when
// localStorage has an invalid value
document.querySelectorAll('.courses > details[id]').forEach((details) => {
  const key = `home:${details.id}`;
  details.open = window.localStorage.getItem(key) !== 'false';
  details.addEventListener('toggle', () => window.localStorage.setItem(key, details.open));
});
