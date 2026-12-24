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
// Another box shifts only the date when the material opens, as many days as its deadline, while it
// has not opened. The ones whose deadline changed without it have a warning until they open
//
// In the page of a student (#234), the deadlines are the ones of the student, over the ones of the
// section: they are extended, never before the ones of the section (data-least of their buttons),
// which are their automatic ones
import _ from '../i18n.js';
import { compactParts, setupMaterialDates } from '../material-dates.js';

// Milliseconds to wait for the answer of a save, which fails after them
const SAVE_TIMEOUT = 20000;
// Time of a deadline whose time the professor leaves empty, the end of the day
const DAY_END = '23:59';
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

export default class DeadlineEditor {
  // The table of the contents, HTMLTableElement
  table;

  // The editor of the deadline, HTMLFormElement, its fields, HTMLInputElement, and the button of
  // the automatic deadline, HTMLButtonElement
  form;

  date;

  time;

  automatic;

  // The box that shifts the next deadlines too, HTMLInputElement, its label, HTMLLabelElement, and
  // the button that saves them, HTMLButtonElement
  shift;

  shiftLabel;

  shiftButton;

  // The button of the deadline that the professor edits, HTMLButtonElement, or null
  button = null;

  // The deadline that the professor edits, Date, or null if the material has none
  current = null;

  // The box that shifts the date when the material opens too, HTMLInputElement, and its label,
  // HTMLLabelElement
  opening;

  openingLabel;

  // Whether the fields have the automatic deadline because its button put it there, to take it
  // again when the others shift, boolean
  restoring = false;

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
    this.date = this.form.elements.date;
    this.time = this.form.elements.time;
    this.firstDate = this.date.min;
    this.automatic = this.form.querySelector('.automatic');
    this.shift = this.form.elements.shift;
    this.shiftLabel = this.form.querySelector('.shift_others');
    this.shiftButton = this.form.querySelector('[type="submit"]');
    this.opening = this.form.elements.shift_start;
    this.openingLabel = this.form.querySelector('.shift_start');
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
      // The error of the last save is not the one of the new values
      this.date.setCustomValidity('');
      this.restoring &&= target === this.shift;
      this.showShift();
    });
    // The buttons and the box do not take the focus, which would save the fields before their click
    this.form.addEventListener('pointerdown', (event) => {
      if (event.target.closest('button, label')) {
        event.preventDefault();
      }
    });
    this.automatic.addEventListener('click', () => this.restore());
    // A shift that could not be saved may be sent again without changing the fields
    this.shiftButton.addEventListener('click', () => {
      if (this.shiftDays() !== 0) {
        this.date.setCustomValidity('');
      }
    });
  }

  // The button of the deadline of the material of the given name. The saves replace the buttons
  buttonOf(material) {
    return [...this.table.querySelectorAll('.edit_deadline')]
      .find((button) => button.dataset.material === material);
  }

  // Puts the fields over the cell of the material, with its deadline, after the save of another
  // one, which keeps them if it fails
  async open(material) {
    if (this.pending && !await this.pending) {
      return;
    }
    this.close();
    this.button = this.buttonOf(material);
    const time = this.button.querySelector('time');
    this.current = time && new Date(time.dateTime);
    this.fill(this.current);
    const { least } = this.button.dataset;
    this.date.min = least ? fieldValues(new Date(least)).date : this.firstDate;
    this.date.setCustomValidity('');
    this.automatic.hidden = this.button.dataset.manual === undefined;
    // Without a deadline there are no days to shift the others
    this.shiftLabel.hidden = !time;
    this.shift.checked = false;
    this.opening.checked = false;
    this.restoring = false;
    this.showShift();
    this.settled = this.values();
    // The fields end at the right of the cell, so they may leave a narrow window by its left
    this.form.style.setProperty('--shift', 0);
    this.button.closest('td').append(this.form);
    const { left } = this.form.getBoundingClientRect();
    this.form.style.setProperty('--shift', `${Math.max(MARGIN - left, 0)}px`);
    this.date.focus();
  }

  // Writes the deadline in the fields, Date, or null for none
  fill(deadline) {
    const values = deadline ? fieldValues(deadline) : { date: '', time: DAY_END };
    this.date.value = values.date;
    this.time.value = values.time;
  }

  // The deadline of the fields, Date, or null without one, to take the automatic one
  deadline() {
    return this.date.value && !this.restoring
      ? new Date(`${this.date.value}T${this.time.value || DAY_END}`) : null;
  }

  // The automatic deadline of a material with dates by hand, Date, or null if it would have none.
  // If the others shift, the ones inside a section go back with it, so it may be another one
  automaticDeadline() {
    const { automatic, restored } = this.button.dataset;
    const text = this.shift.checked ? restored : automatic;
    return text ? new Date(text) : null;
  }

  // The days that the next deadlines shift with the one of the fields, or 0 if they stay
  shiftDays() {
    if (!this.shift.checked || this.date.validity.badInput) {
      return 0;
    }
    const deadline = this.deadline() ?? this.automaticDeadline();
    return deadline ? daysBetween(this.current, deadline) : 0;
  }

  // Whether the material may open later or earlier with its deadline: it has a date of its own when
  // it opens, which has not passed. The shift of the next deadlines shifts it already
  mayShiftStart() {
    return this.button.dataset.mayShiftStart !== undefined && !this.shift.checked
      && this.button.closest('td').dataset.state === 'waiting';
  }

  // Whether the date when the material opens shifts with the deadline of the fields: a new day, or
  // the one that the professor set before by hand, without shifting it
  shiftsStart() {
    const deadline = this.deadline();
    return this.opening.checked && this.mayShiftStart() && deadline !== null
      && (this.button.dataset.manual !== undefined || daysBetween(this.current, deadline) !== 0);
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
        return (isInside && date.getTime() === this.current.getTime())
          || (cell.dataset.state !== 'closed' && (isInside || date > this.current));
      }).length;
  }

  // Shows the automatic deadline, the box of the opening date while it may shift alone, and the
  // button of the shift while the others shift, with how many deadlines change, and the days, e.g.
  // Shift 14 deadlines +7d
  showShift() {
    this.openingLabel.hidden = !this.mayShiftStart();
    const automatic = this.automaticDeadline();
    this.automatic.querySelector('.text').textContent = automatic
      ? Object.values(compactParts(automatic)).join(' ') : _('No deadline');
    const shift = this.shiftDays();
    this.shiftButton.hidden = shift === 0;
    if (shift !== 0) {
      const count = this.shiftedCount();
      const days = `${shift > 0 ? '+' : '−'}${Math.abs(shift)}d`;
      this.shiftButton.textContent = count === 1 ? _('Shift 1 deadline %(days)s', { days })
        : _('Shift %(count)s deadlines %(days)s', { count, days });
    }
  }

  // Takes the automatic deadline again, at once, or after its button if the others shift too
  restore() {
    if (this.shift.checked && !this.pending) {
      this.restoring = true;
      this.fill(this.automaticDeadline());
      this.date.setCustomValidity('');
      this.showShift();
    }
    if (this.shiftDays() === 0) {
      this.send(null);
    }
  }

  // The text of the fields, to know whether they changed, also while a date is not whole, and
  // whether the opening date shifts
  values() {
    return [...[this.date, this.time].map((field) => `${field.value} ${field.validity.badInput}`),
      this.shiftsStart()].join();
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
    if (this.values() === this.settled) {
      this.close();
    } else {
      this.save();
    }
  }

  // Saves the date of the fields, or no date for the automatic deadline. A date that is not whole
  // or valid stays in its field with the message of the browser, until it changes or the focus
  // leaves it again
  save() {
    if (this.pending) {
      return;
    }
    if (this.values() === this.settled && this.shiftDays() === 0) {
      this.close(true);
      return;
    }
    this.settled = this.values();
    this.date.setCustomValidity('');
    if (this.form.reportValidity()) {
      this.send(this.deadline());
    }
  }

  // Sends the deadline of the material (Date, or null for the automatic one), and the days that the
  // next ones shift, once
  send(deadline) {
    if (this.pending) {
      return;
    }
    this.form.ariaBusy = 'true';
    this.pending = this.request(deadline).then((error) => {
      this.pending = null;
      this.form.ariaBusy = 'false';
      if (error) {
        this.date.setCustomValidity(error);
        this.date.reportValidity();
      }
      return !error;
    });
  }

  // Sends the deadline to the server, and shows its answer. Returns the error to show, if any. The
  // request goes on if the professor leaves the page
  async request(deadline) {
    const { material } = this.button.dataset;
    try {
      const response = await fetch(this.table.dataset.deadlineUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': this.table.dataset.csrfToken,
        },
        // In minutes, and in UTC as an offset that every version of Python reads
        body: JSON.stringify({
          material,
          deadline: deadline && `${deadline.toISOString().slice(0, 16)}+00:00`,
          shift_days: this.shiftDays(),
          shift_start: deadline !== null && this.shiftsStart(),
        }),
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
