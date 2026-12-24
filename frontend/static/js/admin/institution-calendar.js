// Form of the calendar of an institution (institution.html): the buttons that add and remove the
// rows of its breaks (FormRows), and the last day of a break, which starts as its first one.
// Without scripts, the server adds an empty row below the others each time that the calendar is
// saved, and ignores the rows without values
import FormRows from '../form-rows.js';

const form = document.getElementById('calendar_form');
const body = form.querySelector('.breaks tbody');
new FormRows(
  body,
  form.querySelector('.add_break'),
  'breaks',
  Number.parseInt(form.dataset.maxBreaks, 10),
).start();

// Most breaks are holidays of one day, and none ends before it starts
body.addEventListener('change', (event) => {
  const row = event.target.closest('tr');
  const first = row.querySelector('.first_day input');
  const last = row.querySelector('.last_day input');
  if (event.target === first && first.value && (!last.value || last.value < first.value)) {
    last.value = first.value;
  }
});
