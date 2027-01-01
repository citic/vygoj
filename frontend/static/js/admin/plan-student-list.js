import {
  fold, keepWidth, searchWords, setupPageFilter,
} from '../filter.js';

// The students of a study plan without their grades, for who manages the academic unit without
// heading it (student_table of student_macros.html), filtered by the words of their names, codes,
// and emails. PlanStudents uses it as the table with the grades (plan-progress.js)
export default class PlanStudentList {
  // The table, HTMLTableElement, its frame, and the container of the frame and of the search, as
  // wide as the table, HTMLElement
  table;

  frame;

  container;

  // The search above the table, HTMLFormElement
  form;

  // The rows with their folded texts, [{ row: HTMLTableRowElement, text: string }]
  rows;

  constructor(table) {
    this.table = table;
    this.frame = table.parentElement;
    this.container = this.frame.parentElement;
    this.form = this.container.querySelector('.list_search');
    this.rows = [...table.tBodies[0].rows].map((row) => ({ row, text: fold(row.textContent) }));
  }

  // Shows the search, which the browser may have filled when the user comes back to the page
  start() {
    setupPageFilter(this.form, () => this.filter());
    this.filter();
  }

  // Forgets the table, which the page is about to replace: it observes nothing out of it
  stop() { // eslint-disable-line class-methods-use-this
  }

  // Shows the students that match the search, or all without one
  filter() {
    const words = searchWords(this.form);
    keepWidth(this.container, words.length > 0, () => this.show([]));
    const found = this.show(words);
    this.frame.hidden = !found;
    this.container.querySelector('#plan_students_empty').hidden = found;
    this.form.querySelector('.clear').hidden = this.form.querySelector('input').value === '';
  }

  // Shows only the students that have the words, and returns whether there are any
  show(words) {
    this.rows.forEach(({ row, text }) => {
      row.hidden = !words.every((word) => text.includes(word));
    });
    return this.rows.some(({ row }) => !row.hidden);
  }
}
