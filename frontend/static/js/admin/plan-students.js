import FloatingForm from '../floating-form.js';
import PlanProgress from './plan-progress.js';
import PlanStudentList from './plan-student-list.js';

// The students of the study plans of an academic unit (student_macros.html), only in the page of
// who manages it, with their grades in the courses of the chosen plan (PlanProgress) for who heads
// the unit, or without them for the others (PlanStudentList). The name of a
// student opens the form that corrects their data, or removes them from the plan, over the table,
// and the server answers the plans and the students again after a change
export default class PlanStudents {
  // The section of the page with the students, HTMLElement
  section;

  // The form that is open, FloatingForm
  form;

  // The table of the students, PlanProgress or PlanStudentList, or null without students
  table = null;

  constructor(section) {
    this.section = section;
    this.form = new FloatingForm(
      section.dataset.csrfToken,
      (html, { dataset }) => this.replace(html, dataset.url),
      (form) => this.float(form),
    );
  }

  async start() {
    this.section.addEventListener('click', (event) => {
      const button = event.target.closest('.open_form');
      if (button) {
        this.form.open(button);
      }
    });
    await this.showTable();
  }

  // The field of the search, HTMLInputElement, or null without students
  get search() {
    return this.section.querySelector('.plan_students input[type="search"]');
  }

  // Shows the table of the students, if there are any, filtered by the text of the search
  async showTable() {
    const table = this.section.querySelector('.plan_students table');
    const Table = table?.classList.contains('progress_table') ? PlanProgress : PlanStudentList;
    this.table = table && new Table(table);
    await this.table?.start();
  }

  // Moves the form out of the frame of the table, which would crop it, below the button that opened
  // it
  float(form) {
    const container = this.table.frame.parentElement;
    const { left, bottom } = form.parentElement.getBoundingClientRect();
    const origin = container.getBoundingClientRect();
    form.style.setProperty('--form-left', `${left - origin.left}px`);
    form.style.setProperty('--form-top', `${bottom - origin.top}px`);
    container.append(form);
  }

  // Puts the students that the server answered to the form of the URL in the place of the current
  // ones, with the same search, unless it hides the student who changed, whose name gets the focus
  async replace(html, url) {
    const text = this.search?.value ?? '';
    this.table?.stop();
    // The parser runs no scripts, and the server wrote the fragment with a template
    const list = new DOMParser().parseFromString(html, 'text/html').querySelector('.student_list');
    this.section.querySelector('.student_list').replaceWith(document.adoptNode(list));
    if (this.search) {
      this.search.value = text;
    }
    await this.showTable();
    const button = this.section.querySelector(`.open_form[data-url="${CSS.escape(url)}"]`);
    if (button?.closest('[hidden]')) {
      this.search.value = '';
      this.table.filter();
    }
    button?.focus();
  }
}
