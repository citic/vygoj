// The search above the tables of the professors of an academic unit (professor_macros.html), which
// filters the rows of both, the current and the former ones, while the user types: a professor
// matches if they have every word of the search in their name, base unit, appointment, or status,
// or if the word is their hours per week. Who does not change the professors gets neither their
// hours nor their status. A table without rows that match hides
import {
  fold, keepWidth, searchWords, setupPageFilter,
} from '../filter.js';

export default class ProfessorFilter {
  // Container of the search and of the tables, as wide as them, HTMLElement
  list;

  // Search of the professors, HTMLFormElement, and its field, HTMLInputElement
  form;

  input;

  // The tables, as { table, rows: [{ row, text, hours }] }
  tables;

  constructor(list) {
    this.list = list;
    this.form = list.querySelector('.list_search');
    this.input = this.form.querySelector('input');
    this.tables = [...list.querySelectorAll('.professors_table')].map((table) => ({
      table,
      rows: [...table.tBodies[0].rows].map((row) => ({
        row,
        text: fold([...row.querySelectorAll('.name, .base_unit, .appointment, .status')]
          .map((cell) => cell.textContent).join(' ')),
        hours: row.querySelector('.weekly_hours')?.textContent.trim(),
      })),
    }));
  }

  // Shows the search, with the given text, or else with the one that the browser kept
  start(text = this.input.value) {
    this.input.value = text;
    setupPageFilter(this.form, () => this.filter());
    this.filter();
  }

  // Shows the professors that match the search, or all without one
  filter() {
    const words = searchWords(this.form);
    keepWidth(this.list, words.length > 0, () => this.show([]));
    this.list.querySelector('#professors_empty').hidden = this.show(words);
    this.form.querySelector('.clear').hidden = this.input.value === '';
  }

  // Shows only the professors that have the words, and returns whether there are any
  show(words) {
    this.tables.forEach(({ table, rows }) => {
      rows.forEach(({ row, text, hours }) => {
        row.hidden = !words.every((word) => text.includes(word) || hours === word);
      });
      table.hidden = rows.every(({ row }) => row.hidden);
    });
    return this.tables.some(({ table }) => !table.hidden);
  }

  // Clears the search if it hides the row, e.g. the one that the user changed
  reveal(row) {
    if (row.hidden) {
      this.input.value = '';
      this.filter();
    }
  }
}
