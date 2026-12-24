// The table of the concepts of a student in their page for the professor of their section
// (section_student.html, src/courses/section_student.py), the one of the course page (ConceptTable
// of concept-table.js) with fields and the notes for the professor. The professor types the value
// of each criterion of the rubric in a concept: a value of the levels of a discrete scale (the
// data-values of the header of its column, e.g. 0 to 3), which moves to the next field once it is
// whole, or a number from 0 to 100 in a continuous one. It saves itself when the field is left,
// with the ones of the other criteria, as the server takes them, and the notes, which save
// themselves after a pause or when the field is left (RowSaves); the header of the column of the
// concepts tells whether the changes were saved. The last assessment of a concept closes in the
// page when the server closes it, [+] opens a new one after it closed, and the dates of its
// history show its earlier assessments, read only. The server answers the state of the concept,
// the last row of the table, the grade of the student in the section, which the page shows
// (section-grade.js), and the prerequisites to review before the concepts that the student does
// not achieve. The concept of the fragment of the URL (#concept=<code>, from the table of the
// concepts of the section, or from a prerequisite) shows ready to assess
import _ from '../i18n.js';
import ConceptTable, { inheritedTitle, localTime, showGrade } from '../concept-table.js';
import RowSaves, { SAVE_TIMEOUT } from './row-saves.js';
import showSectionGrade from './section-grade.js';
import './student-tabs.js';

// The notes of an assessment, which follow its values in the row
const NOTE_FIELDS = ['student_notes', 'professor_notes'];
// Milliseconds after the time when the server closes an assessment to close it in the page, so the
// server has closed it when [+] asks for a new one, and the longest delay of setTimeout()
const CLOSE_MARGIN = 1000;
const MAX_DELAY = 2 ** 31 - 1;

class EditableConceptTable extends ConceptTable {
  constructor(table) {
    super(table);
    // URL of the concepts of the student, which the code of each concept follows, string
    this.url = table.dataset.url;
    // Token of the requests that change data, string
    this.csrfToken = table.dataset.csrfToken;
    // The texts of the values of each criterion, or null for a continuous scale, by the position of
    // its column, Array of string[]
    this.values = [...table.querySelectorAll('thead th.criterion')]
      .map((header) => header.dataset.values?.split(' ') ?? null);
    // The saves of the rows, with their state in the header of the column of the concepts and the
    // messages of the ones that failed, one per concept, RowSaves
    const status = document.getElementById('save_status');
    this.saves = new RowSaves(status, document.getElementById('save_messages'));
    // Timers that close the open assessments when the server closes them, Map of
    // HTMLTableRowElement to number
    this.closers = new Map();
    this.states.forEach((state, row) => this.scheduleClose(row, state.closes_in));
    table.addEventListener('input', (event) => this.typed(event.target));
  }

  // Shows the concept of the fragment of the URL, if any, and focuses its first value that the
  // professor may type, or else its [+] after its last assessment closed, so they assess it at once
  showTarget() {
    const row = super.showTarget();
    row?.querySelector('input[type="number"]:not(:disabled), .new_assessment:not([hidden])')
      ?.focus({ preventScroll: true });
    return row;
  }

  // The fields of the assessment in a row, in their order
  static fields(row) {
    return [...row.querySelectorAll('input[type="number"], textarea')];
  }

  // The fields of the values of the criteria of a row, in their order
  static criteria(row) {
    return [...row.querySelectorAll('input[name="criterion"]')];
  }

  // Marks the field of a value invalid while it is not a value of the levels of its discrete scale,
  // and returns whether it is whole: a value of a level that starts no other one, e.g. 1 in a
  // scale of 0 to 3, but not in one with 1 and 10
  checkValue(row, field) {
    const values = this.values[EditableConceptTable.criteria(row).indexOf(field)];
    if (!values) {
      return false;
    }
    const known = values.some((value) => Number(value) === Number(field.value));
    field.setCustomValidity(field.value === '' || known ? '' : _('Type one of these values: %(values)s.', { values: values.join(', ') }));
    return values.includes(field.value)
      && !values.some((value) => value !== field.value && value.startsWith(field.value));
  }

  // A whole value of a discrete scale moves to the next field, and a note saves itself after a
  // pause
  typed(target) {
    const row = target.closest('tr.concept');
    if (!row) {
      return;
    }
    if (target.tagName === 'TEXTAREA') {
      this.saves.delay(target, () => this.saveNote(target));
    } else if (target.type === 'number' && this.checkValue(row, target)) {
      const fields = EditableConceptTable.fields(row);
      const next = fields[fields.indexOf(target) + 1];
      next?.focus();
      if (next?.type === 'number') {
        next.select();
      }
    }
  }

  // A field that changed saves itself when it is left, a value only if it is valid (empty clears
  // it), with the ones of the other criteria (the saved one of an invalid
  // field), and a date of the history shows its assessment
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
      this.save(row, '', {
        criteria: EditableConceptTable.criteria(row).map((field) => {
          const text = field.checkValidity() ? field.value : field.defaultValue;
          return text === '' ? null : Number(text);
        }),
      });
    }
  }

  // [+] opens a new assessment of its concept, which starts empty
  clicked(target) {
    super.clicked(target);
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
    const waiting = EditableConceptTable.fields(row).filter((field) => this.saves.waiting(field));
    waiting.forEach((field) => this.saveNote(field));
    if (waiting.length === 0 && !this.saves.busy(row)) {
      const state = this.states.get(row);
      this.applyState(row, {
        ...state, editable: false, can_open: true, closes_in: null,
      }, false);
    }
  }

  // Saves the note now, without waiting for its timer
  saveNote(field) {
    this.saves.cancel(field);
    this.save(field.closest('tr'), '', { [field.name]: field.value });
  }

  // Sends the fields to the URL of the concept of the row plus the path, after the saves of the
  // row that the server has not answered yet, and shows the state that it answers. reset fills the
  // fields with the last assessment of the answer, e.g. a new one, which starts empty
  save(row, path, fields, reset = false) {
    return this.saves.save(row, row.dataset.concept, () => this.post(row, path, fields, reset));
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
        signal: AbortSignal.timeout(SAVE_TIMEOUT),
      });
      // Errors out of the controller, e.g. a session that ended, may answer HTML
      const answer = await response.json().catch(() => ({}));
      if (answer.state) {
        this.apply(row, answer, reset || response.status === 409);
      }
      if (!response.ok) {
        const category = response.status === 409 ? 'warning' : 'error';
        const text = `${name}: ${answer.error ?? response.statusText}`;
        this.saves.showMessage(concept, category, text);
      }
      return response.ok;
    } catch {
      const text = _('The change of %(concept)s could not be saved. Check your connection and '
        + 'try again.', { concept: name });
      this.saves.showMessage(concept, 'error', text);
      return false;
    }
  }

  // Shows the state of the assessments of the concept of the row: the dates of its history, the
  // values of earlier assessments that count as placeholders, [+] after its last assessment closed,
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
    const saved = state.history.at(-1)?.criteria ?? [];
    EditableConceptTable.criteria(row).forEach((input, index) => {
      const inherited = state.inherited[index];
      input.placeholder = inherited ? String(inherited.value) : '';
      input.title = inherited ? inheritedTitle(inherited.time) : '';
      EditableConceptTable.setSaved(input, String(saved[index] ?? ''));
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

  // Shows the prerequisites to review before the concepts that the student does not achieve, from
  // the fragment of concept_suggestions.html that the server answers, below the names of the
  // concepts of every row, since a change of a concept also changes the ones that depend on it.
  // The ones that stay the same are not replaced, so their links keep the focus, and the button
  // that opened the side panel (aria-expanded) closes it again
  showSuggestions(html) {
    // The parser runs no scripts, and the server wrote the fragment with a template
    const notes = new Map([...new DOMParser().parseFromString(html, 'text/html')
      .querySelectorAll('.prerequisites')].map((note) => [note.dataset.concept, note]));
    this.states.forEach((state, row) => {
      const shown = row.querySelector('.prerequisites');
      const note = notes.get(row.dataset.concept);
      if (!note) {
        shown?.remove();
      } else if (!shown) {
        row.querySelector('th.name').append(document.adoptNode(note));
      } else if (EditableConceptTable.closedNote(shown) !== note.innerHTML) {
        shown.replaceWith(document.adoptNode(note));
      }
    });
  }

  // The HTML of a note with its buttons as the server writes them, before one opened the side panel
  static closedNote(note) {
    const copy = note.cloneNode(true);
    copy.querySelectorAll('[aria-expanded]')
      .forEach((button) => button.setAttribute('aria-expanded', 'false'));
    return copy.innerHTML;
  }

  // Shows the answer of the server for the row: the state of its concept, the last row, the grade
  // of the student in the section, and the prerequisites to review
  apply(row, {
    state, total, grade, suggestions,
  }, reset) {
    this.applyState(row, state, reset);
    if (typeof suggestions === 'string') {
      this.showSuggestions(suggestions);
    }
    if (grade) {
      showSectionGrade(grade);
    }
    if (total) {
      showGrade(this.table.querySelector('tfoot .achievement'), total.achievement);
      this.table.querySelectorAll('tfoot .criterion').forEach((cell, index) => {
        showGrade(cell, total.criteria[index]);
      });
    }
  }

  // Keeps the saved value of the field (defaultValue), without changing the one that it shows,
  // which follows it until the professor types
  static setSaved(field, saved) {
    const { value } = field;
    field.defaultValue = saved;
    field.value = value;
  }

  // Fills the fields of the row with the values and notes of the assessment
  static fill(row, assessment) {
    EditableConceptTable.criteria(row).forEach((field, index) => {
      field.value = assessment.criteria?.[index] ?? '';
      field.setCustomValidity('');
    });
    NOTE_FIELDS.forEach((name) => {
      row.querySelector(`[name="${name}"]`).value = assessment[name] ?? '';
    });
  }

  // Saves the notes that wait for their timers before it shows the assessment of the date chosen
  // in the history of the row
  showAssessment(row) {
    this.saves.flush();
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
}

const table = document.getElementById('concept_table');
if (table) {
  // eslint-disable-next-line no-new -- the table listens to its rows and its search
  new EditableConceptTable(table);
}
