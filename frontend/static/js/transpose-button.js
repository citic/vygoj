// Returns the button in the corner of a table that puts its rows in the columns and its columns in
// the rows, HTMLButtonElement, with the title that tells what it will show, e.g. "Show the students
// in the rows". The table listens to its click, keeps the choice of the user, and gives the focus
// to the button that it has then. The tables of the progress of a section
// (section/progress-table.js) and the schedule of the week of an offer (admin/week-schedule.js)
// have it
export default function transposeButton(title) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'transpose small quiet neutral material-symbols-outlined';
  button.title = title;
  button.ariaLabel = title;
  button.textContent = 'pivot_table_chart';
  return button;
}
