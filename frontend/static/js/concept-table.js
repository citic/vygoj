// The table of the concepts of a student of a section with their assessments (#228,
// templates/concept_macros.html), read only: the Concepts tab of the course page (course.js), and
// the base of the table of the page of the student for the professor of their section, who edits
// it (section/student-concepts.js). The dates of the history of a concept show its earlier
// assessments, and the last one again; the times are in the time zone of the browser (the server
// writes them in UTC for the page without scripts), also the ones of the values of earlier
// assessments that count, in the titles of their cells. The search above the table filters its
// concepts by their name, code, or topics. The concept of the fragment of the URL
// (#concept=<code>), e.g. of the link of a prerequisite to review below the name of another
// concept, shows in the middle of the window. The frame of the table scrolls it sideways only while
// it is wider than the page, so its headers stick to the window
import _ from './i18n.js';
import { fold, searchWords, setupPageFilter } from './filter.js';

// Format of the times of the assessments, in the language of the page and the time zone of the
// browser
const TIME_FORMAT = { dateStyle: 'medium', timeStyle: 'short' };
// The fragment of the URL that names a concept, e.g. #concept=loop. It names no element: after it
// loads a page whose fragment names one that does not take the focus, e.g. a row, Chromium
// removes the focus from the field that the page focused
const TARGET_PATTERN = /^concept=(.+)$/;

// The time of an ISO text in the time zone and the language of the browser
export function localTime(iso) {
  return new Date(iso).toLocaleString(document.documentElement.lang, TIME_FORMAT);
}

// The title of a value of an earlier assessment that counts, with its time
export function inheritedTitle(time) {
  return _('Value of %(time)s', { time: localTime(time) });
}

// Shows a grade of the server, { text, level }, in the cell: its text as a percentage in the color
// of its level, or nothing without a grade
export function showGrade(cell, { text, level }) {
  cell.textContent = text ? `${text}%` : '';
  if (level) {
    cell.dataset.gradeLevel = level;
  } else {
    delete cell.dataset.gradeLevel;
  }
}

// Shows notes in the cell as text, a paragraph per line, as the server writes them
function showNotes(cell, notes) {
  cell.replaceChildren(...(notes ?? '').split('\n').filter((line) => line.trim()).map((line) => {
    const paragraph = document.createElement('p');
    paragraph.textContent = line;
    return paragraph;
  }));
}

export default class ConceptTable {
  constructor(table) {
    // The table of the concepts, HTMLTableElement
    this.table = table;
    // Frame of the table, which scrolls it sideways while it is wider than the page, HTMLElement
    this.frame = table.closest('.table_frame');
    // Search of the concepts, HTMLFormElement
    this.form = document.querySelector(`form[aria-controls="${table.id}"]`);
    // State of the assessments of each concept, as the server answers it, Map of
    // HTMLTableRowElement to Object
    this.states = new Map();
    table.querySelectorAll('tr.concept').forEach((row) => {
      this.states.set(row, JSON.parse(row.dataset.state));
      ConceptTable.showTimes(row);
    });
    const observer = new ResizeObserver(() => this.fitFrame());
    observer.observe(table);
    observer.observe(this.frame);
    table.addEventListener('change', (event) => this.changed(event.target));
    table.addEventListener('click', (event) => this.clicked(event.target));
    setupPageFilter(this.form, () => this.filter());
    this.showTarget();
    window.addEventListener('hashchange', () => this.showTarget());
  }

  // Marks the concept of the fragment of the URL, if any (data-target), and shows it in the middle
  // of the window, away from the headers and the last row that stick to it. A search that hides it
  // is cleared. Returns its row, or undefined without it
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
    if (row?.hidden) {
      this.form.querySelector('input[type="search"]').value = '';
      this.filter();
    }
    row?.scrollIntoView({ block: 'center' });
    return row;
  }

  // The link of a prerequisite changes the fragment of the URL, which shows its row, but the link
  // of the fragment that the URL already has changes nothing, so its row shows here
  clicked(target) {
    const link = target.closest('.prerequisites a');
    if (link && link.hash === window.location.hash) {
      this.showTarget();
    }
  }

  // Lets the frame scroll the table sideways while the table is wider than the page (data-wide of
  // courses.css); otherwise the frame only clips it, so the headers and the last row stick to the
  // window, not to the frame
  fitFrame() {
    this.frame.toggleAttribute('data-wide', this.table.offsetWidth > this.frame.clientWidth);
  }

  // Shows the times of the history of the row, and of the values of earlier assessments that
  // count, in the time zone of the browser
  static showTimes(row) {
    row.querySelectorAll('.history option').forEach((option) => {
      option.textContent = localTime(option.dataset.time);
    });
    row.querySelectorAll('[data-inherited-time]').forEach((element) => {
      element.title = inheritedTitle(element.dataset.inheritedTime);
    });
  }

  // A date of the history shows its assessment
  changed(target) {
    if (target.classList.contains('history')) {
      this.showAssessment(target.closest('tr.concept'));
    }
  }

  // Shows the assessment of the date chosen in the history of the row: an earlier one read only
  // (data-past), or the last one as it is
  showAssessment(row) {
    const state = this.states.get(row);
    const { value } = row.querySelector('.history');
    const assessment = state.history.find(({ id }) => String(id) === value);
    const isLatest = assessment === state.history.at(-1);
    this.show(row, assessment, isLatest);
    row.toggleAttribute('data-past', !isLatest);
  }

  // Shows the values and the notes for the student of the assessment in the cells of the row: the
  // last one with the values of earlier assessments that count in the criteria that it has not
  // recorded, in gray (data-inherited-time), as the server writes them
  show(row, assessment, isLatest) {
    const { inherited } = this.states.get(row);
    row.querySelectorAll('td.criterion').forEach((cell, index) => {
      const value = assessment.criteria[index] ?? null;
      const earlier = isLatest && value === null ? inherited[index] : null;
      cell.textContent = String(value ?? earlier?.value ?? '');
      if (earlier) {
        cell.dataset.inheritedTime = earlier.time;
        cell.title = inheritedTitle(earlier.time);
      } else {
        delete cell.dataset.inheritedTime;
        cell.removeAttribute('title');
      }
    });
    showNotes(row.querySelector('td.student_notes'), assessment.student_notes);
  }

  // Shows the concepts whose name, code, or topics have every word of the search, and the topics
  // of the ones that it shows; without a search, every row
  filter() {
    const words = searchWords(this.form);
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
