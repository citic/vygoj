import { fold, searchWords, setupPageFilter } from '../filter.js';
import setupTableFile from '../table-file.js';

// The Students tab of the page of a section (section_students.html): the form that adds students
// from a file or a text, and the filter of the table of students, by the words of their name,
// email, type of enrollment, and status

const input = document.getElementById('students_file');
if (input) {
  setupTableFile(input, document.getElementById('students_emails'));
}

const table = document.getElementById('students_table');
if (table) {
  const form = document.querySelector('.section_students > .list_search');
  const rows = [...table.tBodies[0].rows].map((row) => ({
    row,
    text: fold([...row.querySelectorAll('.fullname, .email, .type, .status')]
      .map((cell) => cell.textContent).join(' ')),
  }));
  setupPageFilter(form, () => {
    const words = searchWords(form);
    rows.forEach(({ row, text }) => {
      row.hidden = !words.every((word) => text.includes(word));
    });
    const empty = rows.every(({ row }) => row.hidden);
    table.hidden = empty;
    form.querySelector('.clear').hidden = form.querySelector('input').value === '';
    document.getElementById('students_empty').hidden = !empty;
  });
}
