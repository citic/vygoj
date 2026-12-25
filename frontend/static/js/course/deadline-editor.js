// The deadlines of the contents of a course that the professor sets by hand for the section that
// they see (#214). Each deadline is a button (deadline_macros.html), which puts the fields of its
// date and time over its cell (the deadline_editor template of course.html), in the time zone of
// the browser. A change saves itself when the focus leaves the fields, or with Enter, and Escape
// drops it. Without a date, the material takes its automatic deadline again, from the catalog of
// the course, which a button of the editor shows for the ones set by hand. The server answers the
// cells of the material, of the ones inside it, which may take its deadline, of the sections that
// contain it, which follow their last activity, and of the others that shift.
//
// The professor may shift the deadlines that follow it the same days (#235), with a box that is
// never checked when the editor opens. Then the change does not save itself: a button tells how
// many deadlines shift, and how much, and saves them. The server decides which ones do
// (src/courses/deadline_shift.py)
//
// The professor may also change when the material opens, while it has not opened (data-start of its
// button), e.g. an exam that moves to an earlier date, with other fields in a fieldset that comes
// collapsed, unless that date is by hand already, or did not change with the deadline, which has a
// warning until the material opens. Each date has its button that takes the automatic one again,
// and only the dates that change are sent
//
// In the page of a student (#234), the deadlines are the ones of the student, over the ones of the
// section: they are extended, never before the ones of the section (data-least of their buttons),
// which are their automatic ones. A material may open earlier for the student (data-early)
import setExpanded from '../fieldset-toggles.js';
import _ from '../i18n.js';
import { compactParts, setupMaterialDates } from '../material-dates.js';

// Milliseconds to wait for the answer of a save, which fails after them
const SAVE_TIMEOUT = 20000;
// Time of a deadline whose time the professor leaves empty, the end of the day
const DAY_END = '23:59';
// Time when a material opens if the professor leaves it empty, the beginning of the day
const DAY_START = '00:00';
// Milliseconds of a day
const DAY = 86400000;
// Least pixels between the fields and the left of the window
const MARGIN = 8;

// The date in the values of the fields of dates and times, in the time zone of the browser, e.g.
// { date: '2026-12-27', time: '23:59' }
function fieldValues(date) {
  const pad = (number, size = 2) => String(number).padStart(size, '0');
  return {
    date: `${pad(date.getFullYear(), 4)}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`,
    time: `${pad(date.getHours())}:${pad(date.getMinutes())}`,
  };
}

// The days from a date to another one, by the calendar of the browser, whatever their times
function daysBetween(first, last) {
  const day = (date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
  return Math.round((day(last) - day(first)) / DAY);
}

// The date in ISO 8601 for the server, in minutes, and in UTC as an offset that every version of
// Python reads, or null
function isoText(date) {
  return date && `${date.toISOString().slice(0, 16)}+00:00`;
}

// The fields of a date and time of a material, its deadline or when it opens, with the button that
// takes the automatic one again
class DateFields {
  // The fields, HTMLInputElement, and the button, HTMLButtonElement
  date;

  time;

  button;

  // The time of a date whose time the professor leaves empty, string
  emptyTime;

  // The date of the material when the editor opened, Date, or null if it had none, and the text of
  // the fields then, string
  current = null;

  initial = '';

  // Whether the professor typed in the fields, and whether they have the automatic date because its
  // button put it there, to take it again, boolean
  edited = false;

  restoring = false;

  constructor(date, time, button, emptyTime) {
    this.date = date;
    this.time = time;
    this.button = button;
    this.emptyTime = emptyTime;
  }

  // Shows the date of a material, Date, or null for none, and the button if it is by hand
  open(date, isManual) {
    this.current = date;
    this.fill(date);
    this.initial = this.text;
    this.edited = false;
    this.restoring = false;
    this.button.hidden = !isManual;
    this.setError('');
  }

  // Writes the date in the fields, Date, or null for none
  fill(date) {
    const values = date ? fieldValues(date) : { date: '', time: this.emptyTime };
    this.date.value = values.date;
    this.time.value = values.time;
  }

  // Writes the automatic date, Date, or null for none, to take it again
  restore(automatic) {
    this.restoring = true;
    this.fill(automatic);
    this.setError('');
  }

  // Tells the automatic date in the button, Date, or the text if there is none
  showAutomatic(automatic, none = '') {
    this.button.querySelector('.text').textContent = automatic
      ? Object.values(compactParts(automatic)).join(' ') : none;
  }

  // Whether the element is one of the fields
  has(element) {
    return element === this.date || element === this.time;
  }

  // The date of the fields, Date, or null without one, to take the automatic one
  get value() {
    return this.date.value && !this.restoring
      ? new Date(`${this.date.value}T${this.time.value || this.emptyTime}`) : null;
  }

  // The text of the fields, to know whether they changed, also while a date is not whole
  get text() {
    return [this.date, this.time].map((field) => `${field.value} ${field.validity.badInput}`)
      .join();
  }

  // Whether the professor changed the date
  get changed() {
    return this.restoring || (this.edited && this.text !== this.initial);
  }

  setError(error) {
    this.date.setCustomValidity(error);
  }
}

export default class DeadlineEditor {
  // The table of the contents, HTMLTableElement
  table;

  // The editor of the dates, HTMLFormElement, and the fields of the deadline and of the date when
  // the material opens, DateFields
  form;

  deadline;

  opening;

  // The fieldset of the date when the material opens, HTMLFieldSetElement
  openingSet;

  // The box that shifts the next deadlines too, HTMLInputElement, its label, HTMLLabelElement, and
  // the button that saves them, HTMLButtonElement
  shift;

  shiftLabel;

  shiftButton;

  // The button of the deadline that the professor edits, HTMLButtonElement, or null
  button = null;

  // The fields when the editor opened, or when their last save failed, which do not save again when
  // the focus leaves them, string
  settled = '';

  // The first date that the field takes for a section, string
  firstDate;

  // The save that the server has not answered, Promise of whether it worked, or null
  pending = null;

  constructor(table) {
    this.table = table;
    const template = document.getElementById('deadline_editor');
    this.form = document.importNode(template.content, true).querySelector('form');
    const { elements } = this.form;
    this.deadline = new DateFields(
      elements.date,
      elements.time,
      this.form.querySelector('.automatic'),
      DAY_END,
    );
    this.opening = new DateFields(
      elements.start_date,
      elements.start_time,
      this.form.querySelector('.automatic_start'),
      DAY_START,
    );
    this.openingSet = this.form.querySelector('.opening');
    this.firstDate = elements.date.min;
    this.shift = elements.shift;
    this.shiftLabel = this.form.querySelector('.shift_others');
    this.shiftButton = this.form.querySelector('[type="submit"]');
    table.addEventListener('click', ({ target }) => {
      const button = target.closest('.edit_deadline');
      if (button) {
        this.open(button.dataset.material);
      }
    });
    this.form.addEventListener('submit', (event) => {
      event.preventDefault();
      this.save();
    });
    this.form.addEventListener('focusout', ({ relatedTarget }) => this.leave(relatedTarget));
    this.form.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        this.close(true);
      }
    });
    this.form.addEventListener('input', ({ target }) => {
      [this.deadline, this.opening].forEach((fields) => {
        // The error of the last save is not the one of the new values
        fields.setError('');
        if (fields.has(target)) {
          fields.edited = true;
          fields.restoring = false;
        }
      });
      this.showShift();
    });
    // Below the last materials, the fields, or the ones that expand later, may leave the window
    new ResizeObserver(() => this.form.scrollIntoView({ block: 'nearest' })).observe(this.form);
    // The buttons and the box do not take the focus, which would save the fields before their click
    this.form.addEventListener('pointerdown', (event) => {
      if (event.target.closest('button, label')) {
        event.preventDefault();
      }
    });
    this.deadline.button.addEventListener('click', () => {
      this.restore(this.deadline, this.automaticDeadline());
    });
    this.opening.button.addEventListener('click', () => {
      this.restore(this.opening, this.automaticStart());
    });
    // A shift that could not be saved may be sent again without changing the fields
    this.shiftButton.addEventListener('click', () => {
      if (this.shiftDays() !== 0) {
        this.deadline.setError('');
        this.opening.setError('');
      }
    });
  }

  // The button of the deadline of the material of the given name. The saves replace the buttons
  buttonOf(material) {
    return [...this.table.querySelectorAll('.edit_deadline')]
      .find((button) => button.dataset.material === material);
  }

  // Puts the fields over the cell of the material, with its dates, after the save of another one,
  // which keeps them if it fails. The ones of its opening show at first only what the professor
  // should review: a date by hand, or one that did not change with the deadline
  async open(material) {
    if (this.pending && !await this.pending) {
      return;
    }
    this.close();
    this.button = this.buttonOf(material);
    const { dataset } = this.button;
    const time = this.button.querySelector('time');
    this.deadline.open(time && new Date(time.dateTime), dataset.manual !== undefined);
    this.deadline.date.min = dataset.least ? fieldValues(new Date(dataset.least)).date
      : this.firstDate;
    const hasStart = dataset.start !== undefined;
    const isManual = dataset.automaticStart !== undefined;
    this.opening.open(hasStart ? new Date(dataset.start) : null, isManual);
    this.openingSet.hidden = !hasStart;
    this.openingSet.disabled = !hasStart;
    setExpanded(this.openingSet, isManual || this.button.querySelector('.keeps_start') !== null);
    // Without a deadline there are no days to shift the others
    this.shiftLabel.hidden = !time;
    this.shift.checked = false;
    this.showShift();
    this.settled = this.values();
    // The fields end at the right of the cell, so they may leave a narrow window by its left
    this.form.style.setProperty('--shift', 0);
    this.button.closest('td').append(this.form);
    const { left } = this.form.getBoundingClientRect();
    this.form.style.setProperty('--shift', `${Math.max(MARGIN - left, 0)}px`);
    this.deadline.date.focus();
  }

  // The automatic deadline of a material with dates by hand, Date, or null if it would have none.
  // If the others shift, the ones inside a section go back with it, so it may be another one
  automaticDeadline() {
    const { automatic, restored } = this.button.dataset;
    const text = this.shift.checked ? restored : automatic;
    return text ? new Date(text) : null;
  }

  // When the material would open without its date by hand, Date, or null if it is not by hand
  automaticStart() {
    const { automaticStart } = this.button.dataset;
    return automaticStart ? new Date(automaticStart) : null;
  }

  // The days that the next deadlines shift with the one of the fields, or 0 if they stay
  shiftDays() {
    if (!this.shift.checked || this.deadline.date.validity.badInput) {
      return 0;
    }
    const deadline = this.deadline.value ?? this.automaticDeadline();
    return deadline ? daysBetween(this.deadline.current, deadline) : 0;
  }

  // The exercises whose deadline changes in a shift, also the one that the professor edits, as
  // DeadlineShift of deadline_shift.py finds them: the open ones that close later, or that are
  // inside it, and the ones that take its deadline. The ones of a student that already have the
  // date of the section do not go to an earlier one
  shiftedCount() {
    const { number } = this.button.closest('td').dataset;
    const earlier = this.shiftDays() < 0;
    return [...this.table.querySelectorAll('tr:has(.progress[data-points]) > td.deadline')]
      .filter((cell) => {
        const time = cell.querySelector('.dates .finish time');
        if (!time) {
          return false;
        }
        const date = new Date(time.dateTime);
        const least = cell.querySelector('.edit_deadline')?.dataset.least;
        if (earlier && least && date <= new Date(least)) {
          return false;
        }
        const isInside = `${cell.dataset.number}.`.startsWith(`${number}.`);
        return (isInside && date.getTime() === this.deadline.current.getTime())
          || (cell.dataset.state !== 'closed' && (isInside || date > this.deadline.current));
      }).length;
  }

  // Shows the automatic dates, and the button of the shift while the others shift, with how many
  // deadlines change, and the days, e.g. Shift 14 deadlines +7d
  showShift() {
    this.deadline.showAutomatic(this.automaticDeadline(), _('No deadline'));
    this.opening.showAutomatic(this.automaticStart());
    const shift = this.shiftDays();
    this.showShiftedStart(shift);
    this.shiftButton.hidden = shift === 0;
    if (shift !== 0) {
      const count = this.shiftedCount();
      const days = `${shift > 0 ? '+' : '−'}${Math.abs(shift)}d`;
      this.shiftButton.textContent = count === 1 ? _('Shift 1 deadline %(days)s', { days })
        : _('Shift %(count)s deadlines %(days)s', { count, days });
    }
  }

  // Shows when the material opens after a shift of the days, which moves it as its deadline, unless
  // the professor chose another date, or it opens earlier only for a student
  showShiftedStart(days) {
    const { current, edited, restoring } = this.opening;
    if (!current || edited || restoring || this.button.dataset.early !== undefined) {
      return;
    }
    const start = new Date(current);
    start.setDate(start.getDate() + days);
    this.opening.fill(start);
  }

  // Takes the automatic date of the fields again, Date, or null for none, at once, or after the
  // button of the shift if the others shift too
  restore(fields, automatic) {
    if (this.pending) {
      return;
    }
    fields.restore(automatic);
    this.showShift();
    if (this.shiftDays() === 0) {
      this.settled = this.values();
      this.send();
    }
  }

  // The text of the fields, to know whether they changed after their last save
  values() {
    return [this.deadline, this.opening].map((fields) => `${fields.text} ${fields.restoring}`)
      .join();
  }

  // Whether there is nothing to save: no date changed since the editor opened, or since a save that
  // failed, and the others do not shift
  isSettled() {
    return this.shiftDays() === 0 && (this.values() === this.settled
      || !(this.deadline.changed || this.opening.changed));
  }

  // Removes the fields, and gives the focus back to the button if asked to
  close(focus = false) {
    const { button } = this;
    this.button = null;
    this.form.remove();
    if (focus) {
      button?.focus();
    }
  }

  // The focus went to another element (null if to none): saves the fields if they changed, but not
  // if other deadlines shift, which wait for their button. The focus is still in them when the
  // professor only goes to another window
  leave(target) {
    if (!this.button || this.pending || this.form.contains(target)
      || this.form.contains(document.activeElement) || this.shiftDays() !== 0) {
      return;
    }
    if (this.isSettled()) {
      this.close();
    } else {
      this.save();
    }
  }

  // Saves the dates of the fields, or no date for an automatic one. A date that is not whole or
  // valid stays in its field with the message of the browser, until it changes or the focus leaves
  // it again
  save() {
    if (this.pending) {
      return;
    }
    if (this.isSettled()) {
      this.close(true);
      return;
    }
    this.settled = this.values();
    this.deadline.setError('');
    this.opening.setError('');
    if (this.form.reportValidity()) {
      this.send();
    }
  }

  // Sends the dates of the material that changed, and the days that the next ones shift, once. An
  // error shows in the field of the deadline, unless only the opening changed
  send() {
    if (this.pending) {
      return;
    }
    this.form.ariaBusy = 'true';
    this.pending = this.request().then((error) => {
      this.pending = null;
      this.form.ariaBusy = 'false';
      if (error) {
        const fields = this.deadline.changed ? this.deadline : this.opening;
        fields.setError(error);
        fields.date.reportValidity();
      }
      return !error;
    });
  }

  // The body of the request of a change (check_deadline() of section_deadline.py), with only the
  // dates that change, null to take the automatic ones
  changes() {
    const changes = {
      material: this.button.dataset.material,
      shift_days: this.shiftDays(),
    };
    if (this.deadline.changed) {
      changes.deadline = isoText(this.deadline.value);
    }
    // A shift would move the opening that the professor wrote, also if it is the one of before
    if (this.opening.changed || (this.opening.edited && changes.shift_days !== 0)) {
      changes.start = isoText(this.opening.value);
    }
    return changes;
  }

  // Sends the changes to the server, and shows its answer. Returns the error to show, if any. The
  // request goes on if the professor leaves the page
  async request() {
    const { material } = this.button.dataset;
    try {
      const response = await fetch(this.table.dataset.deadlineUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': this.table.dataset.csrfToken,
        },
        body: JSON.stringify(this.changes()),
        keepalive: true,
        signal: AbortSignal.timeout(SAVE_TIMEOUT),
      });
      if (response.ok) {
        this.show(await response.text(), material);
        return '';
      }
      if (response.status === 400) {
        return (await response.json()).error;
      }
    } catch (error) {
      // The network, the time, or an answer that is not of the server: the same message
    }
    return _('The deadline could not be saved. Reload the page and try again.');
  }

  // Puts the cells that the server answered in the place of the ones of their rows. The focus goes
  // back to the deadline if it was in its fields
  show(html, material) {
    const focused = this.form.contains(document.activeElement);
    this.close();
    const cells = new Map([...this.table.querySelectorAll('td.deadline[data-number]')]
      .map((cell) => [cell.dataset.number, cell]));
    // The parser runs no scripts, and the server wrote the fragment with a template
    const added = [...new DOMParser().parseFromString(html, 'text/html')
      .querySelectorAll('td.deadline')].map((cell) => document.adoptNode(cell));
    added.forEach((cell) => cells.get(cell.dataset.number)?.replaceWith(cell));
    setupMaterialDates(added);
    if (focused) {
      this.buttonOf(material)?.focus();
    }
  }
}
