// Form of the settings of a section (section.html): enables its button when the required fields are
// filled, suggests the weeks of each duration, estimates the end and archive dates, skipping the
// weeks without lessons of its institution, tells its other days without lessons, and asks before
// Cancel leaves it changed. All the fields but the password are read only for its professors when
// somebody else coordinates the course. The server checks every field again
import copyField from '../copy-field.js';
import { LessonCalendar, addDays } from './lesson-calendar.js';

// Fields that currentValues() leaves out: the token of the form, which nobody changes, and the
// password, which is compared with the one of the page
const NOT_COMPARED = ['csrf_token', 'password'];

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

  // The days without lessons of the institution of the section, LessonCalendar
  calendar;

  // Hints with the weeks that the estimate of the end date skips, and with the days without lessons
  // that do not move the dates of the section, HTMLElement
  skippedHint;

  holidaysHint;

  // Fields of the dates, the duration, and its weeks, HTMLInputElement and HTMLSelectElement
  start;

  end;

  archive;

  duration;

  weeksField;

  // Button that estimates the end and archive dates, HTMLButtonElement
  estimateButton;

  // Button that sends the form, HTMLInputElement, or null if it changes nothing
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
    this.start = form.elements.start_date;
    this.end = form.elements.end_date;
    this.archive = form.elements.archive_date;
    this.duration = form.elements.duration;
    this.weeksField = form.elements.weeks;
    this.estimateButton = form.querySelector('.estimate');
    this.saveButton = form.querySelector('input[type="submit"]');
    const { self_enroll: selfEnroll, manual_enroll: manualEnroll } = form.elements;
    this.methods = selfEnroll ? [selfEnroll, manualEnroll] : [];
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
    [this.start, this.weeksField].forEach((field) => {
      field.addEventListener('change', () => this.periodChanged());
    });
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
    const cancel = this.form.querySelector('.cancel');
    const askToLeave = (event) => {
      // eslint-disable-next-line no-alert -- a native dialog is enough to confirm leaving a form
      if (this.hasChanges() && !window.confirm(cancel.dataset.confirm)) {
        event.preventDefault();
      }
    };
    cancel.addEventListener('click', askToLeave);
    // The forms of the office hours and the assistants, below this one, and of the Others,
    // Students, and Letter tabs load the page again, which loses its changes. The ones that remove
    // an assistant or a student ask that later (confirm.js), only if the professor accepts to lose
    // the changes
    const forms = ':is(.office_hours, .assistants, .task_dates, .section_students, .section_letter)'
      + ' form[method="post"]';
    document.querySelectorAll(forms).forEach((form) => {
      form.addEventListener('submit', askToLeave);
    });
  }

  // Whether the form has changes that are not saved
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

  // The start date or the weeks changed: the dates are estimated again, unless the professor wrote
  // them, who gets the button to estimate them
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
    const taught = this.calendar.teach(this.start.value, weeks);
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
      ? this.calendar.holidays(this.start.value, this.end.value) : [];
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
   * Return the values of the fields, but the ones of NOT_COMPARED, as JSON, to compare them
   * @returns {string}
   */
  currentValues() {
    const fields = [...this.form.elements].filter((field) => field.name
      && !NOT_COMPARED.includes(field.name) && field.type !== 'submit');
    return JSON.stringify(fields.map((field) => (
      field.type === 'checkbox' ? field.checked : field.value)));
  }
}

const form = document.getElementById('section_form');
if (form) {
  // eslint-disable-next-line no-new -- the manager listens to the form
  new SectionFormManager(form);
}
