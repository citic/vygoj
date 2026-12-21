// The saves of the rows of a table whose fields save themselves, in the page of a student for the
// professor of their section (section_student.html): the concepts (student-concepts.js) and the
// tasks of the components of tasks (task-grades.js). The saves of a row go one after another, so
// the last change wins; a note saves itself NOTES_DELAY after its last key, or when its field is
// left. The output of the table tells the state of its saves: saving while the server has not
// answered one, not saved while a row has an error or a note waits for its timer, and saved after a
// save worked; a row whose saves failed keeps its message in the message log of the table until
// its next saves work. The notes that wait save when the page hides, and leaving the page while
// a save waits for its answer asks first
import _ from '../i18n.js';

// Milliseconds without typing in a note before it saves itself
const NOTES_DELAY = 5000;
// Milliseconds to wait for the answer of a save, which fails after them
export const SAVE_TIMEOUT = 20000;
// Texts of the states of the saves
const SAVE_STATES = {
  unsaved: _('Not saved'),
  saving: _('Saving...'),
  saved: _('Saved'),
  error: _('Not saved'),
};
// Icons of the messages of the saves, as the message_log of site.css
const CATEGORY_ICONS = {
  warning: ['warning', _('Warning')],
  error: ['error', _('Error')],
};

export default class RowSaves {
  // The state of the saves of the table, HTMLOutputElement, and the messages of the rows whose
  // saves failed, HTMLUListElement
  status;

  messages;

  // Timers of the notes that will save themselves, and their saves, Map of HTMLTextAreaElement to
  // number and to Function
  timers = new Map();

  noteSaves = new Map();

  // The last save of each row, Map of HTMLTableRowElement to Promise
  queues = new Map();

  // Saves that the server has not answered yet, number
  pending = 0;

  // Saves of each row that have not ended yet, Map of HTMLTableRowElement to number
  rowSaves = new Map();

  // Rows with a save that failed among the ones that have not ended yet, and rows whose last saves
  // failed, until their next ones work, Set of HTMLTableRowElement
  failed = new Set();

  errors = new Set();

  // Whether a change was saved since the page loaded, so the output tells it, boolean
  saved = false;

  constructor(status, messages) {
    this.status = status;
    this.messages = messages;
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        this.flush();
      }
    });
    window.addEventListener('beforeunload', (event) => {
      this.flush();
      if (this.pending > 0) {
        event.preventDefault();
      }
    });
  }

  // Runs the save of the note after NOTES_DELAY without typing, replacing its timer
  delay(field, save) {
    clearTimeout(this.timers.get(field));
    this.timers.set(field, setTimeout(save, NOTES_DELAY));
    this.noteSaves.set(field, save);
    this.showStatus();
  }

  // Forgets the timer of the note, which saves now
  cancel(field) {
    clearTimeout(this.timers.get(field));
    this.timers.delete(field);
    this.noteSaves.delete(field);
  }

  // Whether the note waits for its timer
  waiting(field) {
    return this.timers.has(field);
  }

  // Whether the row has saves that have not ended
  busy(row) {
    return this.rowSaves.get(row) > 0;
  }

  // Runs the saves of the notes that wait for their timers
  flush() {
    [...this.noteSaves.values()].forEach((save) => save());
  }

  // Runs send(), which sends a change of the row and returns a promise of whether the server saved
  // it, after the saves of the row that have not ended, and returns its promise. key names the
  // message of the row
  save(row, key, send) {
    this.pending += 1;
    this.rowSaves.set(row, (this.rowSaves.get(row) ?? 0) + 1);
    this.showStatus();
    const saved = (this.queues.get(row) ?? Promise.resolve())
      .then(send)
      .then((ok) => this.finish(row, key, ok));
    this.queues.set(row, saved);
    return saved;
  }

  // Ends a save of the row. When its last save ends, the row has an error if one of them failed,
  // whose message stays until they all work
  finish(row, key, ok) {
    this.pending -= 1;
    const left = this.rowSaves.get(row) - 1;
    this.rowSaves.set(row, left);
    if (!ok) {
      this.failed.add(row);
    }
    if (left === 0) {
      if (this.failed.delete(row)) {
        this.errors.add(row);
      } else {
        this.errors.delete(row);
        this.showMessage(key);
        this.saved = true;
      }
    }
    this.showStatus();
  }

  // Shows the state of the saves in the output of the table
  showStatus() {
    let status = '';
    if (this.pending > 0) {
      status = 'saving';
    } else if (this.errors.size > 0) {
      status = 'error';
    } else if (this.timers.size > 0) {
      status = 'unsaved';
    } else if (this.saved) {
      status = 'saved';
    }
    this.status.dataset.status = status;
    this.status.textContent = SAVE_STATES[status] ?? '';
  }

  // Shows the message of the key of the given category, or removes it without a text
  showMessage(key, category, text) {
    this.messages.querySelector(`[data-key="${CSS.escape(key)}"]`)?.remove();
    if (!text) {
      return;
    }
    const item = document.createElement('li');
    item.dataset.category = category;
    item.dataset.key = key;
    const [iconName, label] = CATEGORY_ICONS[category];
    const icon = document.createElement('span');
    icon.className = 'icon';
    icon.setAttribute('role', 'img');
    icon.setAttribute('aria-label', label);
    icon.title = label;
    icon.textContent = iconName;
    const paragraph = document.createElement('p');
    paragraph.textContent = text;
    item.append(icon, paragraph);
    this.messages.append(item);
  }
}
