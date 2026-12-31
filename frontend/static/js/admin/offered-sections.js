import CourseCoordinator from './course-coordinator.js';
import CurriculumGrid from './curriculum-grid.js';
import EditableTree from './editable-tree.js';
import ReservedDegrees from './reserved-degrees.js';
import SectionProfessors from './section-professors.js';
import WeekSchedule from './week-schedule.js';

// The key of localStorage with the view of the courses that the user chose, the same one for every
// offer: table, the first one, or curriculum
const VIEW_KEY = 'offers/view';

// The courses of the chosen offer of an academic unit with their sections
// (offered_section_macros.html), below the table of the offers (offers.js), in two views: a table
// whose courses fold their sections, and the curriculum of the study plan, where each course has a
// tab per section, and one after them that adds the next one. Both have the same forms, the one of
// a section and the one of who coordinates a course. The schedule of the week, below them, follows
// the course or section that the user clicks, or that gets the focus. The server answers the three
// after each change
export default class OfferedSections extends EditableTree {
  // The courses in the curriculum, CurriculumGrid
  grid;

  // The section whose tab each course shows, by the id of the course: Map<string, string>. The
  // courses that show their own tab are not in it
  chosen = new Map();

  // The schedule of the week, WeekSchedule
  schedule;

  // Whether a change without a form is on its way to the server, so a double click sends one
  isSaving = false;

  constructor(section) {
    super(section, '.section_list');
    this.grid = new CurriculumGrid(section.querySelector('.offered_courses'));
    this.schedule = new WeekSchedule(section);
  }

  start() {
    super.start();
    this.schedule.start();
    this.section.addEventListener('click', ({ target }) => this.choose(target));
    // Only the focus of the keyboard: the one of the pointer comes before the click, and the
    // schedule would grow over the button before the pointer releases it
    this.section.addEventListener('focusin', ({ target }) => {
      if (target.matches(':focus-visible')) {
        this.choose(target);
      }
    });
    this.section.addEventListener('click', ({ target }) => {
      const button = target.closest('.section_list button');
      if (button?.matches('.views button')) {
        window.localStorage.setItem(VIEW_KEY, button.dataset.view);
        this.form.close();
        this.showView();
      } else if (button?.matches('.add_section')) {
        this.addSection(button);
      } else if (button?.matches('.delete_section')) {
        this.ask(button, button.dataset.deleteUrl, button.dataset.deleteQuestion);
      } else if (button?.matches('.adopt_section')) {
        this.ask(button, button.dataset.url, button.dataset.question);
      }
    });
    // The change events of the tab controls do not bubble
    this.section.addEventListener('change', ({ target }) => {
      if (target.matches('.course_tabs')) {
        this.form.close();
        this.keepTab(target);
        this.choose(target);
      }
    }, { capture: true });
  }

  // Prepares both views, which are empty in a plan without courses of the unit
  setup() {
    super.setup();
    const list = this.section.querySelector(this.list);
    if (list.querySelector('.views')) {
      list.querySelectorAll('.views, .delete_section, .adopt_section').forEach((element) => {
        element.hidden = false;
      });
      this.grid.setup();
      this.showTabs();
      this.showView();
      this.schedule.setup();
      this.markChosen();
    }
  }

  // The form of a section finds its professors and the degrees that it is reserved for, which the
  // ones of complementary and free courses do not have, and starts with the ones that it has, and
  // the one of a course finds who coordinates it
  // eslint-disable-next-line class-methods-use-this -- EditableTree calls it
  prepareForm(form, button) {
    if (form.matches('.coordinator_form')) {
      new CourseCoordinator(form).start();
      return;
    }
    const { professors = '[]', degrees = '[]' } = button.dataset;
    new SectionProfessors(form.querySelector('.professors_field'), JSON.parse(professors)).start();
    const field = form.querySelector('.degrees_field');
    if (field) {
      const { course } = button.closest('[data-course]').dataset;
      new ReservedDegrees(field, course, JSON.parse(degrees)).start();
    }
  }

  // Views -----------------------------------------------------------------------------------------

  // Shows the view that the user chose, and hides the other one
  showView() {
    const buttons = [...this.section.querySelectorAll('.views button')];
    const stored = window.localStorage.getItem(VIEW_KEY);
    const { view } = (buttons.find(({ dataset }) => dataset.view === stored) ?? buttons[0]).dataset;
    buttons.forEach((button) => {
      const isChosen = button.dataset.view === view;
      button.setAttribute('aria-pressed', isChosen);
      this.section.querySelector(`.${button.dataset.view}_view`).hidden = !isChosen;
    });
  }

  // Remembers the tab that a course shows
  keepTab(tabs) {
    const { section } = tabs.tabs[tabs.selectedIndex].dataset;
    if (section) {
      this.chosen.set(tabs.dataset.course, section);
    } else {
      this.chosen.delete(tabs.dataset.course);
    }
  }

  // Shows the tabs that the courses had before a change. The course takes the place of a section
  // that was deleted
  showTabs() {
    this.section.querySelectorAll('.course_tabs').forEach((tabs) => {
      const section = this.chosen.get(tabs.dataset.course);
      const index = tabs.tabs.findIndex(({ dataset }) => section && dataset.section === section);
      if (index >= 0) {
        tabs.selectedIndex = index;
      } else {
        this.chosen.delete(tabs.dataset.course);
      }
    });
  }

  // Schedule --------------------------------------------------------------------------------------

  // Shows in the schedule the section of the row of the element, or its course, or the tab that the
  // course of its box shows. Other elements, and the slots of the plan, change nothing. The row or
  // the box is not left behind the schedule
  choose(element) {
    const item = element.closest('.section_list :is(tr, .course)[data-course]');
    if (item) {
      const { course, section } = item.dataset;
      this.schedule.choose(course, item.matches('tr') ? section : this.chosen.get(course));
      this.markChosen();
      this.schedule.uncover(item);
    }
  }

  // Marks the row and the box of what the schedule shows
  markChosen() {
    const { course, section } = this.schedule.chosen ?? {};
    this.section.querySelectorAll('.section_list :is(tr, .course)[data-course]').forEach((item) => {
      item.toggleAttribute('data-chosen', Number(item.dataset.course) === course
        && (item.matches('.course') || Number(item.dataset.section ?? 0) === section));
    });
  }

  // Changes ---------------------------------------------------------------------------------------

  // Adds a section with the number of the button, and without the rest of its data
  async addSection(button) {
    const data = new FormData();
    Object.entries(JSON.parse(button.dataset.values)).forEach(([name, value]) => {
      data.set(name, value);
    });
    await this.save(button, button.dataset.url, data);
  }

  // Sends the change of a button, which deletes a section, or takes the one of a professor into the
  // offer, after asking
  async ask(button, url, question) {
    // eslint-disable-next-line no-alert -- as the other buttons that delete (confirm.js)
    if (window.confirm(question)) {
      await this.save(button, url, new FormData());
    }
  }

  // Sends a change without a form to the URL, and shows its answer, or its error over the views
  async save(button, url, data) {
    if (this.isSaving) {
      return;
    }
    this.isSaving = true;
    this.form.close();
    const { html, errors } = await this.form.request(url, data);
    this.isSaving = false;
    this.section.querySelector('.change_error').textContent = errors ? Object.values(errors)[0] : '';
    if (html) {
      this.replace(html, button);
    }
  }

  // Puts the views that the server answered in the place of the current ones. The course of the
  // button shows the section that the change adds, or else the one that it showed, which gets the
  // focus in the curriculum, as its row does in the table
  replace(html, button) {
    const { course } = button.closest('[data-course]').dataset;
    const ids = this.rowIds();
    this.section.querySelector('.change_error').textContent = '';
    super.replace(html, button);
    const added = this.rowIds().find((id) => !ids.includes(id));
    if (added) {
      this.chosen.set(course, document.getElementById(added).dataset.section);
      this.showTabs();
    }
    const tabs = this.section.querySelector(`.course_tabs[data-course="${CSS.escape(course)}"]`);
    // Neither view takes the focus while it is hidden
    tabs?.panelOf(tabs.selectedIndex).querySelector('.box').focus();
    if (!this.section.contains(document.activeElement)) {
      document.querySelector(`#offered_course_${CSS.escape(course)} .name button`)?.focus();
    }
    this.choose(document.activeElement);
  }
}
