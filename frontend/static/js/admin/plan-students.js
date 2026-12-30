import FloatingForm from '../floating-form.js';
import {
  fold, keepWidth, searchWords, setupPageFilter,
} from '../filter.js';

// The students of the study plans of an academic unit (student_macros.html), only in the page of
// who manages it. The name of a student opens the form that corrects their data, or removes them
// from the plan, over the table, and the server answers the plans and the students again after a
// change. The search above the table filters it by the words of any of its columns
export default class PlanStudents {
  // The section of the page with the students, HTMLElement
  section;

  // The form that is open, FloatingForm
  form;

  constructor(section) {
    this.section = section;
    this.form = new FloatingForm(
      section.dataset.csrfToken,
      (html, { dataset }) => this.replace(html, dataset.url),
    );
  }

  start() {
    this.section.addEventListener('click', (event) => {
      const button = event.target.closest('.open_form');
      if (button) {
        this.form.open(button);
      }
    });
    this.setupFilter();
  }

  // The search, HTMLFormElement, or null without students
  get search() {
    return this.section.querySelector('.list_search');
  }

  // Shows the search, with the given text, or else with the one that the browser kept
  setupFilter(text) {
    const form = this.search;
    if (!form) {
      return;
    }
    const input = form.querySelector('input');
    input.value = text ?? input.value;
    const rows = [...this.section.querySelectorAll('#plan_students_table tbody tr')]
      .map((row) => ({ row, text: fold(row.textContent) }));
    const show = (words) => rows.forEach((student) => {
      student.row.hidden = !words.every((word) => student.text.includes(word));
    });
    const filter = () => {
      const words = searchWords(form);
      keepWidth(form.parentElement, words.length > 0, () => show([]));
      show(words);
      this.section.querySelector('#plan_students_empty').hidden = rows
        .some(({ row }) => !row.hidden);
      form.querySelector('.clear').hidden = input.value === '';
    };
    setupPageFilter(form, filter);
    filter();
  }

  // Puts the students that the server answered to the form of the URL in the place of the current
  // ones, with the same search, unless it hides the student who changed, whose name gets the focus
  replace(html, url) {
    const text = this.search?.querySelector('input').value;
    // The parser runs no scripts, and the server wrote the fragment with a template
    const list = new DOMParser().parseFromString(html, 'text/html').querySelector('.student_list');
    this.section.querySelector('.student_list').replaceWith(document.adoptNode(list));
    this.setupFilter(text);
    const button = this.section.querySelector(`.open_form[data-url="${CSS.escape(url)}"]`);
    if (button?.closest('tr').hidden) {
      this.setupFilter('');
    }
    button?.focus();
  }
}
