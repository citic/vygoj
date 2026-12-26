import _ from '../i18n.js';

// The form of the Students tab of the page of a section (section_students.html) that opens a
// signature sheet of its students in another tab of the browser. Its fields are kept in
// localStorage, by section, since the hours of each one are others

// The fields that are kept, by their names
const TEXTS = ['date', 'start_time', 'end_time', 'description'];
const BOXES = ['uppercase', 'generic'];

class SignatureForm {
  // The form, HTMLFormElement, and its fields, HTMLFormControlsCollection
  form;

  fields;

  // Key of localStorage of the fields of this section, string
  key;

  // Least signatures of a sheet with the names of the students, which has them all, number
  least;

  constructor(form) {
    this.form = form;
    this.fields = form.elements;
    this.key = `section:${form.dataset.section}:signatures`;
    this.least = Number(this.fields.count.min);
    this.restore();
    this.update();
    form.addEventListener('input', () => this.update());
    form.addEventListener('change', () => this.save());
  }

  // A generic sheet has any number of signatures, and no names. The activity ends after it starts
  update() {
    const {
      count, generic, uppercase, start_time: start, end_time: end,
    } = this.fields;
    uppercase.disabled = generic.checked;
    count.min = String(generic.checked ? 1 : this.least);
    end.setCustomValidity(start.value && end.value && end.value <= start.value
      ? _('The end time must be after the start time.') : '');
  }

  // Keep the fields. A number of signatures equal to the suggested one is not kept, so it follows
  // the number of students
  save() {
    const values = Object.fromEntries([
      ...TEXTS.map((name) => [name, this.fields[name].value]),
      ...BOXES.map((name) => [name, this.fields[name].checked]),
    ]);
    const count = this.fields.count.valueAsNumber;
    if (count !== this.least) {
      values.count = count;
    }
    try {
      window.localStorage.setItem(this.key, JSON.stringify(values));
    } catch {
      // Without storage (e.g. a private window), the form starts with the defaults next time
    }
  }

  // Fill the form with the fields kept, checked: localStorage is not trusted. Browsers empty the
  // dates and times that are not valid
  restore() {
    let values;
    try {
      values = JSON.parse(window.localStorage.getItem(this.key));
    } catch {
      return;
    }
    if (!values || typeof values !== 'object') {
      return;
    }
    TEXTS.filter((name) => typeof values[name] === 'string').forEach((name) => {
      const field = this.fields[name];
      field.value = field.maxLength > 0 ? values[name].slice(0, field.maxLength) : values[name];
    });
    BOXES.filter((name) => typeof values[name] === 'boolean').forEach((name) => {
      this.fields[name].checked = values[name];
    });
    const { count } = this.fields;
    // The section may have more students than the last time, and all of them are in the sheet
    const least = this.fields.generic.checked ? 1 : this.least;
    if (Number.isInteger(values.count) && values.count <= Number(count.max)) {
      count.value = String(Math.max(values.count, least));
    }
  }
}

// eslint-disable-next-line no-new -- the object listens to the form
new SignatureForm(document.getElementById('signature_form'));
