// The table of the concepts of a student in their page for the professor of their section
// (section_student.html, src/courses/section_student.py). The professor types the level of each
// dimension of a concept, one digit from 0 to 3, which moves to the next field and saves itself
// when the field is left, and the notes, which save themselves after NOTES_DELAY without typing or
// when the field is left; the row tells whether its changes were saved. [+] opens a new assessment
// of a concept after its last one closed, and the dates of its history show its earlier
// assessments, read only. The server answers the state of the concept and the last row of the
// table, which the page shows. The search above the table filters its concepts by their name,
// code, or topics
import _ from '../i18n.js';
import { fold, searchWords, setupPageFilter } from '../filter.js';

// Milliseconds without typing in a note before it saves itself
const NOTES_DELAY = 5000;
// Fields of an assessment, in the order of the row: the levels of the dimensions and the notes
const LEVEL_FIELDS = ['explains', 'applies', 'transfers'];
const NOTE_FIELDS = ['student_notes', 'professor_notes'];
// A level that the professor types: one digit from 0 to 3
const LEVEL_PATTERN = /^[0-3]$/;
// Format of the times of the assessments, in the language of the page and the time zone of the
// browser
const TIME_FORMAT = { dateStyle: 'medium', timeStyle: 'short' };
// Texts of the states of the saves of a row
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

// The time of an ISO text in the time zone and the language of the browser
function localTime(iso) {
  return new Date(iso).toLocaleString(document.documentElement.lang, TIME_FORMAT);
}

// Shows a grade of the server, { text, level }, in the cell: its text as a percentage in the color
// of its level, or nothing without a grade
function showGrade(cell, { text, level }) {
  cell.textContent = text ? `${text}%` : '';
  if (level) {
    cell.dataset.gradeLevel = level;
  } else {
    delete cell.dataset.gradeLevel;
  }
}

class ConceptTable {
  constructor(table) {
    // The table of the concepts, HTMLTableElement
    this.table = table;
    // URL of the concepts of the student, which the code of each concept follows, string
    this.url = table.dataset.url;
    // Token of the requests that change data, string
    this.csrfToken = table.dataset.csrfToken;
    // Messages of the saves that failed, one per concept, HTMLUListElement
    this.messages = document.getElementById('save_messages');
    // State of the assessments of each concept, as the server answers it, Map of
    // HTMLTableRowElement to Object
    this.states = new Map();
    // Timers of the notes that will save themselves, Map of HTMLTextAreaElement to number
    this.timers = new Map();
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
    table.querySelectorAll('tr.concept').forEach((row) => {
      const history = JSON.parse(row.dataset.history);
      this.states.set(row, { history, editable: !row.querySelector('textarea').disabled });
      ConceptTable.showTimes(row);
    });
    table.addEventListener('input', (event) => this.typed(event.target));
    table.addEventListener('change', (event) => this.changed(event.target));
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
  }

  // The fields of the assessment in a row, in their order
  static fields(row) {
    return [...row.querySelectorAll('input[type="number"], textarea')];
  }

  // Shows the times of the history of the row, and of the levels of earlier assessments that
  // count, in the time zone of the browser (the server writes them in UTC)
  static showTimes(row) {
    row.querySelectorAll('.history option').forEach((option) => {
      option.textContent = localTime(option.dataset.time);
    });
    row.querySelectorAll('input[data-inherited-time]').forEach((input) => {
      input.title = _('Level of %(time)s', { time: localTime(input.dataset.inheritedTime) });
    });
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
      ConceptTable.showStatus(row, 'unsaved');
    } else if (target.type === 'number' && LEVEL_PATTERN.test(target.value)) {
      const fields = ConceptTable.fields(row);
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
      this.showAssessment(row);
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
    ConceptTable.showStatus(row, 'saving');
    const saved = (this.queues.get(row) ?? Promise.resolve())
      .then(() => this.post(row, path, fields, reset))
      .then((ok) => this.finish(row, ok));
    this.queues.set(row, saved);
    return saved;
  }

  // Ends a save of the row. When its last save ends, the row tells whether all of them were saved,
  // or that a note waits for its timer, and the message of a failed one stays until they all work
  finish(row, ok) {
    this.pending -= 1;
    const left = this.rowSaves.get(row) - 1;
    this.rowSaves.set(row, left);
    if (!ok) {
      this.failed.add(row);
    }
    if (left > 0) {
      return;
    }
    if (this.failed.delete(row)) {
      ConceptTable.showStatus(row, 'error');
      return;
    }
    this.showMessage(row.dataset.concept);
    const typing = [...this.timers.keys()].some((field) => row.contains(field));
    ConceptTable.showStatus(row, typing ? 'unsaved' : 'saved');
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
  // its achievement, and the fields of the last assessment, enabled while it is open; reset fills
  // them with its values. An earlier assessment that the professor looks at stays shown, read only
  applyState(row, state, reset) {
    const select = row.querySelector('.history');
    const past = !reset && 'past' in row.dataset ? select.value : null;
    this.states.set(row, state);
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
      input.title = inherited ? _('Level of %(time)s', { time: localTime(inherited.time) }) : '';
    });
    row.querySelector('.new_assessment').hidden = !state.can_open;
    showGrade(row.querySelector('.achievement'), state.achievement);
    if (past !== null && state.history.some(({ id }) => String(id) === past)) {
      select.value = past;
      this.showAssessment(row);
      return;
    }
    if (reset) {
      ConceptTable.fill(row, state.history.at(-1) ?? {});
    }
    ConceptTable.fields(row).forEach((field) => {
      field.disabled = !state.editable;
    });
    delete row.dataset.past;
  }

  // Shows the answer of the server for the row: the state of its concept, and the last row
  apply(row, { state, total }, reset) {
    this.applyState(row, state, reset);
    if (total) {
      Object.entries(total).forEach(([name, grade]) => {
        showGrade(this.table.querySelector(`tfoot .${name}`), grade);
      });
    }
  }

  // Fills the fields of the row with the levels and notes of the assessment
  static fill(row, assessment) {
    [...LEVEL_FIELDS, ...NOTE_FIELDS].forEach((name) => {
      row.querySelector(`[name="${name}"]`).value = assessment[name] ?? '';
    });
  }

  // Shows the assessment of the date chosen in the history of the row: an earlier one read only
  // (data-past), or the last one as it is
  showAssessment(row) {
    this.flush();
    const state = this.states.get(row);
    const { value } = row.querySelector('.history');
    const assessment = state.history.find(({ id }) => String(id) === value);
    const isLatest = assessment === state.history.at(-1);
    ConceptTable.fill(row, assessment);
    ConceptTable.fields(row).forEach((field) => {
      field.disabled = !isLatest || !state.editable;
    });
    if (isLatest) {
      delete row.dataset.past;
    } else {
      row.dataset.past = '';
    }
  }

  // Shows the state of the saves of the row: unsaved, saving, saved, or error
  static showStatus(row, status) {
    const output = row.querySelector('.save_status');
    output.dataset.status = status;
    output.textContent = SAVE_STATES[status];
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

  // Shows the concepts whose name, code, or topics have every word of the search, and the topics
  // of the ones that it shows; without a search, every row
  filter(form) {
    const words = searchWords(form);
    // The topics of the row and the topics that hold them, as { row, level, name }
    const topics = [];
    let shown = 0;
    [...this.table.tBodies[0].rows].forEach((row) => {
      const level = Number(row.dataset.level);
      if (row.classList.contains('topic')) {
        while (topics.length > 0 && topics.at(-1).level >= level) {
          topics.pop();
        }
        topics.push({ row, level, name: fold(row.textContent) });
        row.hidden = words.length > 0;
      } else {
        const text = [...topics.map((topic) => topic.name), fold(row.dataset.concept),
          fold(row.querySelector('.concept_name').textContent)].join(' ');
        row.hidden = !words.every((word) => text.includes(word));
        if (!row.hidden) {
          shown += 1;
          topics.forEach((topic) => {
            topic.row.hidden = false;
          });
        }
      }
    });
    document.getElementById('concepts_empty').hidden = shown > 0 || words.length === 0;
  }
}

const table = document.getElementById('concept_table');
if (table) {
  const concepts = new ConceptTable(table);
  const form = document.querySelector('.student_concepts .list_search');
  setupPageFilter(form, () => concepts.filter(form));
}
