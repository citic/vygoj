// Form of a section of a course (section.html): enables its button when the required fields are
// filled, suggests the weeks of each duration, pads the section numbers (003 005 006) and the
// campus code (05) with zeros, estimates the end and archive dates, skipping the weeks without
// lessons of the chosen institution, tells its other days without lessons, finds its academic
// units (section-units.js), remembers its values for the next new section, and asks before Cancel
// leaves it changed. The fields that a unit decides in a section of its offers are read only, and
// so are all but the password for its professors when somebody else coordinates the course. The
// server checks every field again
import copyField from '../copy-field.js';
import { LessonCalendar, addDays } from './lesson-calendar.js';
import SectionUnits from './section-units.js';

// Key of localStorage with the values of the last section saved in this browser
const STORAGE_KEY = 'section:values';
// Fields that are not remembered by their names: the token of the form and the password of the
// section, never, and the ids of the units, which are remembered with their names
const NOT_REMEMBERED = ['csrf_token', 'password', 'unit_ids'];
// Largest number of a section
const MAX_NUMBER = 999;

/**
 * Return the days as a text, e.g. 2027-03-21 – 2027-03-27, or the only one
 * @param {string} first
 * @param {string} last
 * @returns {string}
 */
function daysText(first, last) {
  return first === last ? first : `${first} – ${last}`;
}

class SectionFormManager {
  // The form of the section, HTMLFormElement
  form;

  // Weeks of each duration, as {duration: weeks}, Object
  weeks;

  // The days without lessons of each institution, LessonCalendar
  calendar;

  // Hints with the weeks that the estimate of the end date skips, and with the days without lessons
  // that do not move the dates of the section, HTMLElement
  skippedHint;

  holidaysHint;

  // Institution of the section, HTMLSelectElement, and its academic units that offer the section,
  // SectionUnits
  institution;

  units;

  // Whether a unit offers the section, and so decides its units and other fields, boolean
  isOffered;

  // Fields of the dates, the duration, its weeks, and the section numbers, HTMLInputElement and
  // HTMLSelectElement
  start;

  end;

  archive;

  duration;

  weeksField;

  number;

  // Field of the campus code, HTMLInputElement
  campusCode;

  // Button that estimates the end and archive dates, HTMLButtonElement
  estimateButton;

  // Button that sends the form (Offer or Save), HTMLInputElement, or null if it changes nothing
  saveButton;

  // Checkboxes of the methods of enrollment, at least one is required, HTMLInputElement[], or none
  // in a section whose students enroll by their study plans
  methods;

  // True if the professor wrote the end or archive date, so they are not estimated again without
  // asking, boolean
  customDates = false;

  // Values of the form when the page was ready, to know if Cancel loses changes, string
  initialValues = '';

  // Field of the password, if the form has it, and its icon buttons that show it and copy it,
  // HTMLInputElement and HTMLButtonElement
  password;

  showButton;

  copyButton;

  constructor(form) {
    this.form = form;
    this.weeks = JSON.parse(form.dataset.weeks);
    this.calendar = new LessonCalendar(JSON.parse(form.dataset.calendar));
    this.skippedHint = form.querySelector('.skipped_weeks');
    this.holidaysHint = form.querySelector('.holidays');
    this.institution = form.elements.institution_id;
    const units = form.querySelector('.section_units');
    this.units = new SectionUnits(units, this.institution);
    this.isOffered = 'fixed' in units.dataset;
    if (!this.isOffered) {
      this.units.start();
    }
    this.start = form.elements.start_date;
    this.end = form.elements.end_date;
    this.archive = form.elements.archive_date;
    this.duration = form.elements.duration;
    this.weeksField = form.elements.weeks;
    this.number = form.elements.number;
    this.campusCode = form.elements.campus_code;
    this.estimateButton = form.querySelector('.estimate');
    this.saveButton = form.querySelector('input[type="submit"]');
    const { self_enroll: selfEnroll, manual_enroll: manualEnroll } = form.elements;
    this.methods = selfEnroll ? [selfEnroll, manualEnroll] : [];
    if ('new' in form.dataset) {
      this.restoreValues();
    }
    this.weeksField.disabled = !this.weeks[this.duration.value];
    if ('unconfigured' in form.dataset) {
      // The offer tells when the lessons start, or not yet, but never when they end
      this.applyEstimate();
    }
    this.customDates = this.hasCustomDates();
    this.showFreeDays();
    this.initialValues = this.currentValues();
    this.addListeners();
    this.setupPassword();
    this.updateSaveButton();
  }

  // The buttons of the password work only with scripts, so they are shown here. Copy is enabled
  // while the field has a password. Who coordinates the course of a section that they do not teach
  // does not get its password
  setupPassword() {
    this.password = this.form.elements.password;
    if (!this.password) {
      return;
    }
    this.showButton = this.form.querySelector('.show_password');
    this.copyButton = this.form.querySelector('.copy_password');
    this.showButton.hidden = false;
    this.copyButton.hidden = false;
    const updateCopy = () => {
      this.copyButton.disabled = this.password.value === '';
    };
    updateCopy();
    this.password.addEventListener('input', updateCopy);
    this.showButton.addEventListener('click', () => this.togglePassword());
    this.copyButton.addEventListener('click', () => copyField(this.password, this.copyButton));
  }

  // Show the password as text, or hide it again, with the icon and name of the next action
  togglePassword() {
    const shown = this.password.type === 'password';
    this.password.type = shown ? 'text' : 'password';
    this.showButton.textContent = shown ? 'visibility_off' : 'visibility';
    this.showButton.setAttribute('aria-pressed', String(shown));
    const label = shown ? this.showButton.dataset.hide : this.showButton.dataset.show;
    this.showButton.setAttribute('aria-label', label);
    this.showButton.title = label;
  }

  addListeners() {
    this.form.addEventListener('input', () => this.updateSaveButton());
    this.form.addEventListener('change', () => this.updateSaveButton());
    this.duration.addEventListener('change', () => this.durationChanged());
    [this.start, this.weeksField, this.institution].forEach((field) => {
      field.addEventListener('change', () => this.periodChanged());
    });
    this.number.addEventListener('change', () => this.padNumbers());
    this.campusCode.addEventListener('change', () => this.padCampusCode());
    [this.end, this.archive].forEach((field) => {
      field.addEventListener('input', () => {
        this.customDates = true;
        this.showFreeDays();
      });
    });
    this.estimateButton.addEventListener('click', () => {
      this.customDates = false;
      this.applyEstimate();
      this.showFreeDays();
    });
    this.form.addEventListener('submit', () => this.rememberValues());
    const cancel = this.form.querySelector('.cancel');
    const askToLeave = (event) => {
      // eslint-disable-next-line no-alert -- a native dialog is enough to confirm leaving a form
      if (this.hasChanges() && !window.confirm(cancel.dataset.confirm)) {
        event.preventDefault();
      }
    };
    cancel.addEventListener('click', askToLeave);
    // The forms of the assistants, below this one, and of the Students tab load the page again,
    // which loses its changes. The ones that remove an assistant or a student ask that later
    // (confirm.js), only if the professor accepts to lose the changes
    const forms = ':is(.assistants, .section_students) form[method="post"]';
    document.querySelectorAll(forms).forEach((form) => {
      form.addEventListener('submit', askToLeave);
    });
  }

  // Whether the form has changes that are not saved. The password is not a remembered value, so it
  // is compared with the one of the page
  hasChanges() {
    return this.currentValues() !== this.initialValues
      || (this.password && this.password.value !== this.password.defaultValue);
  }

  // The button is enabled when the required fields are valid and a method of enrollment is chosen.
  // checkValidity() would expand the collapsed fieldsets with fields that are not valid
  // (fieldset-toggles.js). Who only changes the password does not choose the methods, and who
  // changes nothing has no button
  updateSaveButton() {
    const method = this.methods.length === 0
      || this.methods.some((checkbox) => checkbox.checked || checkbox.disabled);
    if (this.saveButton) {
      this.saveButton.disabled = !method || this.form.matches(':invalid');
    }
  }

  // The duration changed: its weeks are suggested, the longest of its range, and an indefinite
  // section has none
  durationChanged() {
    const weeks = this.weeks[this.duration.value];
    this.weeksField.value = weeks ? String(weeks) : '';
    this.weeksField.disabled = !weeks;
    this.periodChanged();
  }

  // Write each section number with 3 digits, separated by one space (3  5 → 003 005). Texts that
  // are not numbers are left as they are, so the field shows them invalid
  padNumbers() {
    const parts = this.number.value.trim().split(/\s+/).filter((part) => part !== '');
    if (parts.every((part) => /^[0-9]{1,3}$/.test(part))) {
      this.number.value = parts.map((part) => part.padStart(3, '0')).join(' ');
      this.updateSaveButton();
    }
  }

  // Write the campus code with 2 digits (5 → 05). An empty field is the code 00, and a text that
  // is not a number is left as it is, so the field shows it invalid
  padCampusCode() {
    const code = this.campusCode.value.trim();
    if (/^[0-9]$/.test(code)) {
      this.campusCode.value = code.padStart(2, '0');
      this.updateSaveButton();
    }
  }

  // The start date, the weeks, or the institution changed: the dates are estimated again, unless
  // the professor wrote them, who gets the button to estimate them
  periodChanged() {
    if (this.customDates) {
      this.estimateButton.hidden = this.estimate() === null;
    } else {
      this.applyEstimate();
    }
    this.showFreeDays();
  }

  /**
   * Return the end and archive dates estimated from the start date and the weeks: the last day of
   * the last week, counting the one of the start date as the first one, and without counting the
   * weeks without lessons, which are returned too, and the archive date after twice the weeks.
   * Return null without start date or weeks (e.g. indefinite)
   * @returns {{end: string, archive: string, skipped: object[]}|null}
   */
  estimate() {
    const weeks = Number.parseInt(this.weeksField.value, 10);
    if (!this.start.value || this.weeksField.disabled || !(weeks > 0)) {
      return null;
    }
    const taught = this.calendar.teach(this.start.value, weeks, this.institution.value);
    return taught && { ...taught, archive: addDays(this.start.value, weeks * 14) };
  }

  // Write the estimated dates, or empty them if there is no estimate
  applyEstimate() {
    const dates = this.estimate();
    this.end.value = dates ? dates.end : '';
    this.archive.value = dates ? dates.archive : '';
    this.estimateButton.hidden = true;
    this.updateSaveButton();
  }

  // Show the weeks that the end date skips, while it is the estimated one, and the other days
  // without lessons from the start date to the end date
  showFreeDays() {
    const dates = this.estimate();
    const skipped = dates && this.end.value === dates.end ? dates.skipped : [];
    SectionFormManager.showDays(this.skippedHint, skipped.map(({ names, first, last }) => (
      `${names} (${daysText(first, last)})`)));
    const holidays = this.start.value && this.end.value
      ? this.calendar.holidays(this.start.value, this.end.value, this.institution.value) : [];
    SectionFormManager.showDays(this.holidaysHint, holidays.map(({ name, first, last }) => (
      `${name} (${daysText(first, last)})`)));
  }

  /**
   * Show the hint with the texts of some days, or hide it without them
   * @param {HTMLElement} hint
   * @param {string[]} texts
   */
  static showDays(hint, texts) {
    hint.hidden = texts.length === 0;
    hint.querySelector('.dates').textContent = texts.join(', ');
  }

  /**
   * True if the end or archive date has a value that is not the estimate
   * @returns {boolean}
   */
  hasCustomDates() {
    const dates = this.estimate();
    return (this.end.value !== '' && this.end.value !== dates?.end)
      || (this.archive.value !== '' && this.archive.value !== dates?.archive);
  }

  /**
   * Return the fields of the form that are remembered
   * @returns {Array<HTMLInputElement|HTMLSelectElement>}
   */
  rememberedFields() {
    return [...this.form.elements].filter((field) => field.name
      && !NOT_REMEMBERED.includes(field.name) && field.type !== 'submit');
  }

  /**
   * Return the values of the remembered fields, and the units, as JSON, to compare them
   * @returns {string}
   */
  currentValues() {
    const values = Object.fromEntries(this.rememberedFields().map((field) => [field.name,
      field.type === 'checkbox' ? field.checked : field.value]));
    return JSON.stringify({ ...values, units: this.units.chosenItems });
  }

  // Keep the values of the section saved, for the next new section of any course, unless a unit
  // decided them
  rememberValues() {
    if (this.isOffered) {
      return;
    }
    try {
      window.localStorage.setItem(STORAGE_KEY, this.currentValues());
    } catch {
      // Without storage (e.g. a private window), the next section starts with the defaults
    }
  }

  // Fill a new section with the values of the last one saved, with the number after the largest
  // one it had. Values that
  // are not valid anymore (e.g. a currency that the server removed) are skipped
  restoreValues() {
    let values;
    try {
      values = JSON.parse(window.localStorage.getItem(STORAGE_KEY));
    } catch {
      return;
    }
    if (!values || typeof values !== 'object') {
      return;
    }
    this.rememberedFields().forEach((field) => {
      const value = values[field.name];
      if (field.type === 'checkbox' && typeof value === 'boolean') {
        field.checked = value;
      } else if (typeof value === 'string' && (field.tagName !== 'SELECT'
          || [...field.options].some((option) => option.value === value))) {
        field.value = value;
      }
    });
    // Only of the remembered institution, which may not exist anymore
    this.units.restore(this.institution.value === values.institution_id ? values.units : []);
    const numbers = this.number.value.trim().split(/\s+/).map((part) => Number.parseInt(part, 10));
    const last = Math.max(...numbers);
    if (Number.isInteger(last) && last < MAX_NUMBER) {
      this.number.value = String(last + 1).padStart(3, '0');
    }
  }
}

const form = document.getElementById('section_form');
if (form) {
  // eslint-disable-next-line no-new -- the manager listens to the form
  new SectionFormManager(form);
}
