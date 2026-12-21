// The grades of the tasks of the components of tasks of a student in their page for the professor
// of their section (#229, section_student.html, task_macros.html, src/courses/section_student.py),
// in its Others tab: the professor types the score of each task, from 0 to 100 with up to two
// decimals, which saves itself when its field is left (empty clears it), and the notes for the
// student, which save themselves after a pause (RowSaves). The server answers the grade of the
// task, the state of its component (its grade, and the tasks that do not count, crossed out) and
// the grades of the components of nested schemes that have it inside them, by their ids, and the
// grade of the student in the section, which the page shows. The tabs of the page (Concepts
// and Others) follow the fragment of the URL, which keeps the one that the professor chooses, and
// the task of the fragment (#task=<component id>.<number>, from the Others tab of the page of the
// section) shows in the middle of the window with its score focused
import '../components/tab-control.js';
import _ from '../i18n.js';
import { localTime, showGrade } from '../concept-table.js';
import RowSaves, { SAVE_TIMEOUT } from './row-saves.js';
import showSectionGrade from './section-grade.js';

// The fragment of the URL that names a task to grade, e.g. #task=12.3 for the task 3 of the
// component 12
const TARGET_PATTERN = /^task=(\d+)\.(\d+)$/;

// Shows the time of the element (time) in the time zone of the browser
function showTime(element) {
  element.textContent = localTime(element.dateTime);
}

class TaskGrades {
  // The Others tab of the page, with the components, HTMLElement
  panel;

  // The tabs of the page, <tab-control>
  tabs;

  // Token of the requests that change data, string
  csrfToken;

  // The saves of the rows of the tasks, RowSaves
  saves;

  constructor(panel, tabs) {
    this.panel = panel;
    this.tabs = tabs;
    this.csrfToken = panel.dataset.csrfToken;
    const status = document.getElementById('task_save_status');
    this.saves = new RowSaves(status, document.getElementById('task_messages'));
    panel.querySelectorAll('time[datetime]').forEach(showTime);
    panel.addEventListener('input', ({ target }) => this.typed(target));
    panel.addEventListener('change', ({ target }) => this.changed(target));
    tabs.addEventListener('change', ({ target }) => {
      if (target === tabs) {
        window.history.replaceState(null, '', `#${tabs.panelOf(tabs.selectedIndex).id}`);
      }
    });
    this.showTarget();
    window.addEventListener('hashchange', () => this.showTarget());
  }

  // A note saves itself after a pause
  typed(target) {
    if (target.tagName === 'TEXTAREA' && target.closest('tr.task')) {
      this.saves.delay(target, () => this.saveNote(target));
    }
  }

  // A field that changed saves itself when it is left, a score only if it is valid
  changed(target) {
    const row = target.closest('tr.task');
    if (!row) {
      return;
    }
    if (target.tagName === 'TEXTAREA') {
      this.saveNote(target);
    } else if (target.name === 'score') {
      if (!target.checkValidity()) {
        target.reportValidity();
        return;
      }
      this.save(row, { score: target.value === '' ? null : Number(target.value) });
    }
  }

  // Saves the note now, without waiting for its timer
  saveNote(field) {
    this.saves.cancel(field);
    this.save(field.closest('tr.task'), { student_notes: field.value });
  }

  // Sends the fields of the task of the row after its saves that have not ended
  save(row, fields) {
    const component = row.closest('.task_component');
    const key = `${component.dataset.componentId}.${row.dataset.task}`;
    return this.saves.save(row, key, () => this.post(row, component, key, fields));
  }

  // Sends the fields of the task of the row, and shows the answer, or the message of a failure.
  // Returns whether the server saved them
  async post(row, component, key, fields) {
    const label = _('%(component)s, task %(number)s', {
      component: component.dataset.name, number: row.dataset.task,
    });
    try {
      const response = await fetch(`${component.dataset.url}/${row.dataset.task}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': this.csrfToken },
        body: JSON.stringify(fields),
        signal: AbortSignal.timeout(SAVE_TIMEOUT),
      });
      // Errors out of the controller, e.g. a session that ended, may answer HTML
      const answer = await response.json().catch(() => ({}));
      if (response.ok && answer.components) {
        this.apply(row, answer);
      } else if (!response.ok) {
        this.saves.showMessage(key, 'error', `${label}: ${answer.error ?? response.statusText}`);
      }
      return response.ok;
    } catch {
      this.saves.showMessage(key, 'error', _('The change of %(task)s could not be saved. Check '
        + 'your connection and try again.', { task: label }));
      return false;
    }
  }

  // Shows the answer of the server for the task of the row: the time of its last change, the
  // grade of its component and the tasks that do not count, the grades of the components of
  // schemes that have it, and the grade of the student in the section
  apply(row, { task, components, grade }) {
    const date = row.querySelector('.date');
    if (task.time) {
      const time = document.createElement('time');
      time.dateTime = task.time;
      showTime(time);
      date.replaceChildren(time);
    }
    Object.entries(components).forEach(([id, state]) => {
      const component = this.panel.querySelector(`.task_component[data-component-id="${CSS.escape(id)}"]`);
      if (component?.dataset.kind === 'scheme') {
        showGrade(component.querySelector(':scope > .component_grade .grade'), state.grade);
      } else if (component) {
        component.querySelectorAll('tr.task').forEach((taskRow) => {
          taskRow.toggleAttribute('data-dropped', state.dropped.includes(Number(taskRow.dataset.task)));
        });
        showGrade(component.querySelector('tfoot .grade'), state.grade);
      }
    });
    if (grade) {
      showSectionGrade(grade);
    }
  }

  // Selects the tab of the fragment of the URL (#concepts, #others, or a task or a concept to
  // assess), and marks the task of the fragment, if any (data-target), shows it in the middle of
  // the window, and focuses its score
  showTarget() {
    const hash = window.location.hash.slice(1);
    const [, componentId, number] = TARGET_PATTERN.exec(hash) ?? [];
    if (componentId || hash === 'others') {
      this.tabs.selectPanel('others');
    } else if (hash === 'concepts' || hash.startsWith('concept=')) {
      this.tabs.selectPanel('concepts');
    }
    const target = componentId && this.panel.querySelector(
      `[data-component-id="${componentId}"] tr.task[data-task="${number}"]`,
    );
    this.panel.querySelectorAll('tr.task[data-target]').forEach((row) => {
      row.removeAttribute('data-target');
    });
    if (target) {
      target.toggleAttribute('data-target', true);
      target.scrollIntoView({ block: 'center' });
      target.querySelector('input[name="score"]').focus({ preventScroll: true });
    }
  }
}

const panel = document.getElementById('others');
const tabs = document.querySelector('.student_page .student_tabs');
if (panel && tabs) {
  // eslint-disable-next-line no-new -- the grades listen to their fields
  new TaskGrades(panel, tabs);
}
