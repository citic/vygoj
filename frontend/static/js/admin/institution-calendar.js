// Form of the calendar of an institution (institution.html): the buttons that add and remove the
// rows of its breaks, and the last day of a break, which starts as its first one. Without scripts,
// the server adds an empty row below the others each time that the calendar is saved, and ignores
// the rows without values

const form = document.getElementById('calendar_form');
const body = form.querySelector('.breaks tbody');
const addButton = form.querySelector('.add_break');
const maxBreaks = Number.parseInt(form.dataset.maxBreaks, 10);
// Attributes of the fields and labels of a row that have its number, e.g. breaks-0-name
const NUMBERED_ATTRIBUTES = ['name', 'id', 'for', 'aria-describedby'];
// Number of the next row. The numbers of the removed ones are not used again: the server sorts them
let nextNumber = body.rows.length;

// More breaks than the server takes cannot be added
function updateAddButton() {
  addButton.disabled = body.rows.length >= maxBreaks;
}

/**
 * Leave the row without values nor the errors of the server
 * @param {HTMLTableRowElement} row
 */
function clearRow(row) {
  row.querySelectorAll('.field_error').forEach((error) => error.remove());
  row.querySelectorAll('input').forEach((input) => {
    input.removeAttribute('value');
    input.removeAttribute('aria-invalid');
    input.value = input.type === 'checkbox' ? input.value : '';
    input.checked = false;
  });
}

// Add an empty row after the others, a copy of the last one
function addRow() {
  const row = body.rows[body.rows.length - 1].cloneNode(true);
  row.querySelectorAll('input, label').forEach((element) => {
    NUMBERED_ATTRIBUTES.filter((name) => element.hasAttribute(name)).forEach((name) => {
      element.setAttribute(name, element.getAttribute(name)
        .replace(/^breaks-\d+/, `breaks-${nextNumber}`));
    });
  });
  nextNumber += 1;
  clearRow(row);
  body.append(row);
  row.querySelector('input').focus();
  updateAddButton();
}

// Remove the row, or leave it empty if it is the only one, which addRow() copies
function removeRow(row) {
  if (body.rows.length === 1) {
    clearRow(row);
    row.querySelector('input').focus();
    return;
  }
  const next = row.nextElementSibling ?? row.previousElementSibling;
  row.remove();
  next.querySelector('.remove').focus();
  updateAddButton();
}

form.querySelectorAll('.remove, .add_break').forEach((button) => { button.hidden = false; });
updateAddButton();
addButton.addEventListener('click', addRow);
body.addEventListener('click', (event) => {
  const button = event.target.closest('.remove');
  if (button) {
    removeRow(button.closest('tr'));
  }
});

// Most breaks are holidays of one day, and none ends before it starts
body.addEventListener('change', (event) => {
  const row = event.target.closest('tr');
  const first = row.querySelector('.first_day input');
  const last = row.querySelector('.last_day input');
  if (event.target === first && first.value && (!last.value || last.value < first.value)) {
    last.value = first.value;
  }
});
