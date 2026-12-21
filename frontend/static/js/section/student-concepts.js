// The table of the concepts of a student in their page for the professor of their section
// (section_student.html, src/courses/section_student.py), the one of the course page (ConceptTable
// of concept-table.js) with fields and the notes for the professor. The professor types the level
// of each
// dimension of a concept, one digit from 0 to 3, which moves to the next field and saves itself
// when the field is left, and the notes, which save themselves after NOTES_DELAY without typing or
// when the field is left; the header of the column of the concepts tells whether the changes were
// saved. The last assessment of a concept closes in the page when the server closes it, [+] opens
// a new one after it closed, and the dates of its history show its earlier assessments, read only.
// The server answers the state of the concept, the last row of the table, and the grade of the
// student in the section, which the page shows. The concept of the fragment of the URL
// (#concept=<code>, from the table of the concepts of the section) shows in the middle of the
// window, ready to assess
import _ from '../i18n.js';
import ConceptTable, {
  LEVEL_FIELDS, inheritedTitle, localTime, showGrade,
} from '../concept-table.js';

// Milliseconds without typing in a note before it saves itself
const NOTES_DELAY = 5000;
// The notes of an assessment, which follow its levels in the row
const NOTE_FIELDS = ['student_notes', 'professor_notes'];
// A level that the professor types: one digit from 0 to 3
const LEVEL_PATTERN = /^[0-3]$/;
// The fragment of the URL that names a concept to assess, e.g. #concept=loop. It names no element:
// after it loads a page whose fragment names one that does not take the focus, e.g. a row,
// Chromium removes the focus from the field that the page focused
const TARGET_PATTERN = /^concept=(.+)$/;
// Milliseconds after the time when the server closes an assessment to close it in the page, so the
// server has closed it when [+] asks for a new one, and the longest delay of setTimeout()
const CLOSE_MARGIN = 1000;
const MAX_DELAY = 2 ** 31 - 1;
// Texts of the states of the saves of the page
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

// Shows the grade of the student in the section that the server answers, below their name: its
// bar, its percentage, and the grades of its components
function showSectionGrade({ text, level, components }) {
  const grade = document.getElementById('section_grade');
  grade.querySelector('progress').value = Number(text) || 0;
  const data = grade.querySelector('data');
  data.value = text;
  showGrade(data, { text, level });
  Object.entries(components).forEach(([key, value]) => {
    const cell = document.querySelector(`.grade_components [data-component="${key}"]`);
    if (cell) {
      showGrade(cell, value);
    }
  });
}

class EditableConceptTable extends ConceptTable {
  constructor(table) {
    super(table);
    // URL of the concepts of the student, which the code of each concept follows, string
    this.url = table.dataset.url;
    // Token of the requests that change data, string
    this.csrfToken = table.dataset.csrfToken;
    // Messages of the saves that failed, one per concept, HTMLUListElement
    this.messages = document.getElementById('save_messages');
    // State of the saves of the page, in the header of the column of the concepts,
    // HTMLOutputElement
    this.status = document.getElementById('save_status');
    // Timers of the notes that will save themselves, Map of HTMLTextAreaElement to number
    this.timers = new Map();
    // Timers that close the open assessments when the server closes them, Map of
    // HTMLTableRowElement to number
    this.closers = new Map();
    // The last save of each row: the saves of a row go one after another, so the last change wins,
    // Map of HTMLTableRowElement to Promise
    this.queues = new Map();
    // Saves that the server has not answered yet, number
    this.pending = 0;
    // Saves of each row that have not ended yet, Map of HTMLTableRowElement to number
    this.rowSaves = new Map();
    // Rows with a save that failed among the ones that have not ended yet, Set of
    // HTMLTableRowElement
    this.failed = new Set();
    // Rows whose last saves failed, until their next ones work, Set of HTMLTableRowElement
    this.errors = new Set();
    // Whether a change was saved since the page loaded, so the header tells it, boolean
    this.saved = false;
    this.states.forEach((state, row) => this.scheduleClose(row, state.closes_in));
    table.addEventListener('input', (event) => this.typed(event.target));
    table.addEventListener('click', (event) => this.clicked(event.target));
    // Notes that wait to save themselves save when the page hides, and leaving the page before
    // the server answers asks first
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
    this.showTarget();
    window.addEventListener('hashchange', () => this.showTarget());
  }

  // Marks the concept of the fragment of the URL, if any (data-target), shows it in the middle of
  // the window, away from the headers and the last row that stick to it, and focuses its first
  // level that the professor may type, or else its [+] after its last assessment closed, so they
  // assess it at once
  showTarget() {
    let code = null;
    try {
      code = TARGET_PATTERN.exec(decodeURIComponent(window.location.hash.slice(1)))?.[1];
    } catch {
      code = null;
    }
    const row = [...this.states.keys()].find((concept) => concept.dataset.concept === code);
    this.states.forEach((state, concept) => {
      concept.toggleAttribute('data-target', concept === row);
    });
    if (!row) {
      return;
    }
    row.scrollIntoView({ block: 'center' });
    row.querySelector('input[type="number"]:not(:disabled), .new_assessment:not([hidden])')
      ?.focus({ preventScroll: true });
  }

  // The fields of the assessment in a row, in their order
  static fields(row) {
    return [...row.querySelectorAll('input[type="number"], textarea')];
  }

  // A level of one digit moves to the next field, and a note saves itself after NOTES_DELAY
  // without typing
  typed(target) {
    const row = target.closest('tr.concept');
    if (!row) {
      return;
    }
    if (target.tagName === 'TEXTAREA') {
      clearTimeout(this.timers.get(target));
      this.timers.set(target, setTimeout(() => this.saveNote(target), NOTES_DELAY));
      this.showStatus();
    } else if (target.type === 'number' && LEVEL_PATTERN.test(target.value)) {
      const fields = EditableConceptTable.fields(row);
      const next = fields[fields.indexOf(target) + 1];
      next?.focus();
      if (next?.type === 'number') {
        next.select();
      }
    }
  }

  // A field that changed saves itself when it is left, a level only if it is valid (empty clears
  // it), and a date of the history shows its assessment
  changed(target) {
    const row = target.closest('tr.concept');
    if (!row) {
      return;
    }
    if (target.classList.contains('history')) {
      super.changed(target);
    } else if (target.tagName === 'TEXTAREA') {
      this.saveNote(target);
    } else if (target.type === 'number') {
      if (!target.checkValidity()) {
        target.reportValidity();
        return;
      }
      this.save(row, '', { [target.name]: target.value === '' ? null : Number(target.value) });
    }
  }

  // [+] opens a new assessment of its concept, which starts empty
  clicked(target) {
    const button = target.closest('.new_assessment');
    if (button) {
      button.disabled = true;
      const row = button.closest('tr.concept');
      this.save(row, '/new', {}, true).then(() => {
        button.disabled = false;
        row.querySelector('input[type="number"]:not(:disabled)')?.focus();
      });
    }
  }

  // Closes the last assessment of the row in the page when the server closes it, CLOSE_MARGIN after
  // the seconds that it told (none for an assessment that is not open), replacing an earlier timer.
  // A delay that setTimeout() does not take waits for the next load of the page
  scheduleClose(row, seconds) {
    clearTimeout(this.closers.get(row));
    this.closers.delete(row);
    const delay = seconds * 1000 + CLOSE_MARGIN;
    if (typeof seconds === 'number' && delay <= MAX_DELAY) {
      this.closers.set(row, setTimeout(() => this.closeRow(row), delay));
    }
  }

  // Shows the last assessment of the row closed, as the server does after its minutes without
  // changes: its fields read only, and [+]. A note of the row that waits for its timer saves
  // instead, and the server answers whether it arrived in time, as it does for a save that it has
  // not answered yet
  closeRow(row) {
    this.closers.delete(row);
    const waiting = EditableConceptTable.fields(row).filter((field) => this.timers.has(field));
    waiting.forEach((field) => this.saveNote(field));
    if (waiting.length === 0 && !(this.rowSaves.get(row) > 0)) {
      const state = this.states.get(row);
      this.applyState(row, {
        ...state, editable: false, can_open: true, closes_in: null,
      }, false);
    }
  }

  // Saves the note now, without waiting for its timer
  saveNote(field) {
    clearTimeout(this.timers.get(field));
    this.timers.delete(field);
    this.save(field.closest('tr'), '', { [field.name]: field.value });
  }

  // Saves the notes that wait for their timers
  flush() {
    [...this.timers.keys()].forEach((field) => this.saveNote(field));
  }

  // Sends the fields to the URL of the concept of the row plus the path, after the saves of the
  // row that the server has not answered yet, and shows the state that it answers. reset fills the
  // fields with the last assessment of the answer, e.g. a new one, which starts empty
  save(row, path, fields, reset = false) {
    this.pending += 1;
    this.rowSaves.set(row, (this.rowSaves.get(row) ?? 0) + 1);
    this.showStatus();
    const saved = (this.queues.get(row) ?? Promise.resolve())
      .then(() => this.post(row, path, fields, reset))
      .then((ok) => this.finish(row, ok));
    this.queues.set(row, saved);
    return saved;
  }

  // Ends a save of the row. When its last save ends, the row has an error if one of them failed,
  // whose message stays until they all work, and the header tells the state of the page
  finish(row, ok) {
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
        this.showMessage(row.dataset.concept);
        this.saved = true;
      }
    }
    this.showStatus();
  }

  // Shows the state of the saves of the page in the header of the column of the concepts: saving
  // while the server has not answered one, not saved while a row has an error or a note waits for
  // its timer, and saved after a save worked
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

  // Sends the fields of the row, and shows the answer: the state of its concept, also when its last
  // assessment closed (409), whose fields go back to the ones of the server, and the message of a
  // failure. Returns whether the server saved them
  async post(row, path, fields, reset) {
    const { concept } = row.dataset;
    const name = row.querySelector('.concept_name').textContent;
    try {
      const response = await fetch(`${this.url}/${encodeURIComponent(concept)}${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': this.csrfToken },
        body: JSON.stringify(fields),
      });
      // Errors out of the controller, e.g. a session that ended, may answer HTML
      const answer = await response.json().catch(() => ({}));
      if (answer.state) {
        this.apply(row, answer, reset || response.status === 409);
      }
      if (!response.ok) {
        const category = response.status === 409 ? 'warning' : 'error';
        this.showMessage(concept, category, `${name}: ${answer.error ?? response.statusText}`);
      }
      return response.ok;
    } catch {
      const text = _('The change of %(concept)s could not be saved. Check your connection and '
        + 'try again.', { concept: name });
      this.showMessage(concept, 'error', text);
      return false;
    }
  }

  // Shows the state of the assessments of the concept of the row: the dates of its history, the
  // levels of earlier assessments that count as placeholders, [+] after its last assessment closed,
  // its achievement, and the fields of the last assessment, enabled while it is open, until it
  // closes (scheduleClose()); reset fills them with its values. An earlier assessment that the
  // professor looks at stays shown, read only
  applyState(row, state, reset) {
    const select = row.querySelector('.history');
    const past = !reset && 'past' in row.dataset ? select.value : null;
    this.states.set(row, state);
    this.scheduleClose(row, state.closes_in);
    select.replaceChildren(...state.history.toReversed().map(({ id, time }) => {
      const option = document.createElement('option');
      option.value = id;
      option.dataset.time = time;
      option.textContent = localTime(time);
      return option;
    }));
    select.hidden = state.history.length === 0;
    LEVEL_FIELDS.forEach((name) => {
      const input = row.querySelector(`input[name="${name}"]`);
      const inherited = state.inherited[name];
      input.placeholder = inherited ? String(inherited.level) : '';
      input.title = inherited ? inheritedTitle(inherited.time) : '';
    });
    row.querySelector('.new_assessment').hidden = !state.can_open;
    showGrade(row.querySelector('.achievement'), state.achievement);
    if (past !== null && state.history.some(({ id }) => String(id) === past)) {
      select.value = past;
      this.showAssessment(row);
      return;
    }
    if (reset) {
      EditableConceptTable.fill(row, state.history.at(-1) ?? {});
    }
    EditableConceptTable.fields(row).forEach((field) => {
      field.disabled = !state.editable;
    });
    row.removeAttribute('data-past');
  }

  // Shows the answer of the server for the row: the state of its concept, the last row, and the
  // grade of the student in the section
  apply(row, { state, total, grade }, reset) {
    this.applyState(row, state, reset);
    if (grade) {
      showSectionGrade(grade);
    }
    if (total) {
      Object.entries(total).forEach(([name, value]) => {
        showGrade(this.table.querySelector(`tfoot .${name}`), value);
      });
    }
  }

  // Fills the fields of the row with the levels and notes of the assessment
  static fill(row, assessment) {
    [...LEVEL_FIELDS, ...NOTE_FIELDS].forEach((name) => {
      row.querySelector(`[name="${name}"]`).value = assessment[name] ?? '';
    });
  }

  // Saves the notes that wait for their timers before it shows the assessment of the date chosen
  // in the history of the row
  showAssessment(row) {
    this.flush();
    super.showAssessment(row);
  }

  // Fills the fields of the row with the assessment, disabled for an earlier one, or for the last
  // one after it closed
  show(row, assessment, isLatest) {
    const state = this.states.get(row);
    EditableConceptTable.fill(row, assessment);
    EditableConceptTable.fields(row).forEach((field) => {
      field.disabled = !isLatest || !state.editable;
    });
  }

  // Shows the message of the concept of the given category, or removes it without a text
  showMessage(concept, category, text) {
    this.messages.querySelector(`[data-concept="${CSS.escape(concept)}"]`)?.remove();
    if (!text) {
      return;
    }
    const item = document.createElement('li');
    item.dataset.category = category;
    item.dataset.concept = concept;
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

const table = document.getElementById('concept_table');
if (table) {
  // eslint-disable-next-line no-new -- the table listens to its rows and its search
  new EditableConceptTable(table);
}
