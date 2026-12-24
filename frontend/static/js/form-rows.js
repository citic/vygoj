// Rows of a list of a form that the user adds and removes, e.g. the breaks of the calendar of an
// institution (admin/institution-calendar.js) or the jobs of a résumé (user/resume-form.js). The
// fields of each row are numbered as WTForms names the ones of a FieldList (breaks-0-name). The
// server ignores the rows without values, and always sends one at least, which add() copies

// Attributes of the fields and labels of a row that have its number
const NUMBERED_ATTRIBUTES = ['name', 'id', 'for', 'aria-describedby'];
// The fields of a row
const FIELDS = 'input, select, textarea';

export default class FormRows {
  // The element whose children are the rows, HTMLElement, and the button that adds one,
  // HTMLButtonElement
  list;

  addButton;

  // Name of the list, which starts the names of its fields, string, and most rows, number
  prefix;

  maxRows;

  // Number of the next row, number. The numbers of the removed rows are not used again: the server
  // sorts them
  nextNumber;

  constructor(list, addButton, prefix, maxRows) {
    this.list = list;
    this.addButton = addButton;
    this.prefix = prefix;
    this.maxRows = maxRows;
    this.nextNumber = list.children.length;
  }

  // Shows the buttons, and adds and removes the rows with them
  start() {
    this.addButton.hidden = false;
    this.list.querySelectorAll('.remove').forEach((button) => { button.hidden = false; });
    this.addButton.addEventListener('click', () => this.add());
    this.list.addEventListener('click', ({ target }) => {
      const button = target.closest('.remove');
      if (button) {
        this.remove([...this.list.children].find((row) => row.contains(button)));
      }
    });
    this.update();
  }

  // More rows than the server takes cannot be added
  update() {
    this.addButton.disabled = this.list.children.length >= this.maxRows;
  }

  // Leaves the row without values nor the errors of the server
  static clear(row) {
    row.querySelectorAll('.field_error').forEach((error) => error.remove());
    row.querySelectorAll(FIELDS).forEach((field) => {
      field.removeAttribute('aria-invalid');
      if (field.localName === 'select') {
        field.selectedIndex = 0;
      } else if (field.type === 'checkbox') {
        field.checked = false;
      } else {
        field.value = '';
      }
    });
  }

  // Adds an empty row after the others, a copy of the last one, and goes to its first field
  add() {
    const row = this.list.lastElementChild.cloneNode(true);
    const start = new RegExp(`^${this.prefix}-\\d+`);
    row.querySelectorAll(`${FIELDS}, label`).forEach((element) => {
      NUMBERED_ATTRIBUTES.filter((name) => element.hasAttribute(name)).forEach((name) => {
        element.setAttribute(name, element.getAttribute(name)
          .replace(start, `${this.prefix}-${this.nextNumber}`));
      });
    });
    this.nextNumber += 1;
    FormRows.clear(row);
    this.list.append(row);
    row.querySelector(FIELDS).focus();
    this.update();
  }

  // Removes the row, or leaves it empty if it is the only one, which add() copies
  remove(row) {
    if (this.list.children.length === 1) {
      FormRows.clear(row);
      row.querySelector(FIELDS).focus();
    } else {
      const next = row.nextElementSibling ?? row.previousElementSibling;
      row.remove();
      next.querySelector('.remove').focus();
      this.update();
    }
  }
}
