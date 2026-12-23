// The deadlines of the contents of a course that the professor sets by hand for the section that
// they see (#214). Each deadline is a button (deadline_macros.html), which puts the fields of its
// date and time over its cell (the deadline_editor template of course.html), in the time zone of
// the browser. A change saves itself when the focus leaves the fields, or with Enter, and Escape
// drops it. Without a date, the material takes its automatic deadline again, from the catalog of
// the course, which a button of the editor shows for the ones set by hand. The server answers the
// cells of the material, of the ones inside it, which may take its deadline, and of the sections
// that contain it, which follow their last activity
import _ from '../i18n.js';
import { compactParts, setupMaterialDates } from '../material-dates.js';

// Milliseconds to wait for the answer of a save, which fails after them
const SAVE_TIMEOUT = 20000;
// Time of a deadline whose time the professor leaves empty, the end of the day
const DAY_END = '23:59';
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

export default class DeadlineEditor {
  // The table of the contents, HTMLTableElement
  table;

  // The editor of the deadline, HTMLFormElement, its fields, HTMLInputElement, and the button of
  // the automatic deadline, HTMLButtonElement
  form;

  date;

  time;

  automatic;

  // The button of the deadline that the professor edits, HTMLButtonElement, or null
  button = null;

  // The fields when the editor opened, or when their last save failed, which do not save again when
  // the focus leaves them, string
  settled = '';

  // The save that the server has not answered, Promise of whether it worked, or null
  pending = null;

  constructor(table) {
    this.table = table;
    const template = document.getElementById('deadline_editor');
    this.form = document.importNode(template.content, true).querySelector('form');
    this.date = this.form.elements.date;
    this.time = this.form.elements.time;
    this.automatic = this.form.querySelector('.automatic');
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
    // The error of the last save is not the one of the new values
    this.form.addEventListener('input', () => this.date.setCustomValidity(''));
    // The button does not take the focus, which would save the fields before its click
    this.automatic.addEventListener('pointerdown', (event) => event.preventDefault());
    this.automatic.addEventListener('click', () => this.send(null));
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
    const values = time ? fieldValues(new Date(time.dateTime)) : { date: '', time: DAY_END };
    this.date.value = values.date;
    this.time.value = values.time;
    this.date.setCustomValidity('');
    const { manual, automatic } = this.button.dataset;
    this.automatic.hidden = manual === undefined;
    this.automatic.querySelector('.text').textContent = automatic
      ? Object.values(compactParts(new Date(automatic))).join(' ') : _('No deadline');
    this.settled = this.values();
    // The fields end at the right of the cell, so they may leave a narrow window by its left
    this.form.style.setProperty('--shift', 0);
    this.button.closest('td').append(this.form);
    const { left } = this.form.getBoundingClientRect();
    this.form.style.setProperty('--shift', `${Math.max(MARGIN - left, 0)}px`);
    this.date.focus();
  }

  // The text of the fields, to know whether they changed, also while a date is not whole
  values() {
    return [this.date, this.time].map((field) => `${field.value} ${field.validity.badInput}`).join();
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

  // The focus went to another element (null if to none): saves the fields if they changed. The
  // focus is still in them when the professor only goes to another window
  leave(target) {
    if (!this.button || this.pending || this.form.contains(target)
      || this.form.contains(document.activeElement)) {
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
    if (this.values() === this.settled) {
      this.close(true);
      return;
    }
    this.settled = this.values();
    this.date.setCustomValidity('');
    if (this.form.reportValidity()) {
      this.send(this.date.value
        ? new Date(`${this.date.value}T${this.time.value || DAY_END}`) : null);
    }
  }

  // Sends the deadline of the material (Date, or null for the automatic one), once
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
          material, deadline: deadline && `${deadline.toISOString().slice(0, 16)}+00:00`,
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
    new DOMParser().parseFromString(html, 'text/html').querySelectorAll('td.deadline')
      .forEach((cell) => {
        const added = document.adoptNode(cell);
        cells.get(added.dataset.number)?.replaceWith(added);
        setupMaterialDates(added);
      });
    if (focused) {
      this.buttonOf(material)?.focus();
    }
  }
}
