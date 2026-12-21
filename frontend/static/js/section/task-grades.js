// The grades of the tasks of the components of tasks of a student in their page for the professor
// of their section (#229, section_student.html, task_macros.html, src/courses/section_student.py),
// in its Others tab: the professor types the score of each task, from 0 to 100 with up to two
// decimals, which saves itself when its field is left (empty clears it), or, in a component
// graded with a scale or with a rubric, chooses the level of the task or of each criterion from
// a list: the value of a level of a discrete scale, or the range of a level of a continuous one,
// whose value the professor types in the field after the list (scale-ranges.js). Their values
// save themselves when their field changes, the ones of every criterion of the task at once,
// never a value out of the range of its level, and the server computes the score of the task
// from them. The notes for the student and for the professor save themselves after a pause
// (RowSaves). The server
// answers the grade of the task, the state of its component (its grade, and the tasks that do not
// count, crossed out) and the grades of the components of nested schemes that have it inside
// them, by their ids, and the grade of the student in the section, which the page shows. The tabs
// of the page (Concepts and Others) follow the fragment of the URL, which keeps the one that the
// professor chooses, and the task of the fragment (#task=<component id>.<number>, from the Others
// tab of the page of the section) shows in the middle of the window with its first field focused
import '../components/tab-control.js';
import _ from '../i18n.js';
import { localTime, showGrade } from '../concept-table.js';
import RowSaves, { SAVE_TIMEOUT } from './row-saves.js';
import {
  checkValue, levelsOf, showRange, valueOf,
} from './scale-ranges.js';
import showSectionGrade from './section-grade.js';

// The fragment of the URL that names a task to grade, e.g. #task=12.3 for the task 3 of the
// component 12
const TARGET_PATTERN = /^task=(\d+)\.(\d+)$/;

// Shows the time of the element (time) in the time zone of the browser
function showTime(element) {
  element.textContent = localTime(element.dateTime);
}

// Returns the number of the text of a field, or null for an empty one
function numberOf(text) {
  return text === '' ? null : Number(text);
}

// Returns the value of the field of a criterion to save: its value, or the saved one while it is
// out of the range of its level (a select is always valid)
function criterionValue(field) {
  return numberOf(field.checkValidity() ? field.value : field.defaultValue);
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
    panel.querySelectorAll('tr.task select').forEach((select) => {
      const field = valueOf(select);
      if (field) {
        showRange(select, field);
      }
    });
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

  // A note saves itself after a pause, and the value of a continuous scale shows whether it is in
  // the range of its level while it is typed
  typed(target) {
    if (!target.closest('tr.task')) {
      return;
    }
    const levels = levelsOf(target);
    if (target.tagName === 'TEXTAREA') {
      this.saves.delay(target, () => this.saveNote(target));
    } else if (levels) {
      checkValue(levels, target);
    }
  }

  // A field that changed saves itself when it is left. The level of a continuous scale shows its
  // range in the field of its value, which saves itself if it is in that range, or saves no value
  // when no level is chosen
  changed(target) {
    const row = target.closest('tr.task');
    if (!row) {
      return;
    }
    const field = valueOf(target);
    if (target.tagName === 'TEXTAREA') {
      this.saveNote(target);
    } else if (field) {
      showRange(target, field);
      if (field.checkValidity() && field.value !== field.defaultValue) {
        this.saveValue(row, field);
      }
    } else if (['score', 'criterion', 'scale_value'].includes(target.name)) {
      if (!target.checkValidity()) {
        target.reportValidity();
        return;
      }
      this.saveValue(row, target);
    }
  }

  // Saves the value of the field of the row: a score, the value of the scale of the task, or the
  // values of every criterion of the task
  saveValue(row, field) {
    this.save(row, field.name === 'criterion'
      ? { criteria: [...row.querySelectorAll('[name="criterion"]')].map(criterionValue) }
      : { [field.name]: numberOf(field.value) });
  }

  // Saves the note now, without waiting for its timer
  saveNote(field) {
    this.saves.cancel(field);
    this.save(field.closest('tr.task'), { [field.name]: field.value });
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
  // score that the server computed from its scale or its rubric, and their saved values (the
  // defaultValue of the fields of continuous scales, which a criterion out of the range of its
  // level sends), the grade of its component and the tasks that do not count, the grades of the
  // components of schemes that have it, and the grade of the student in the section
  apply(row, { task, components, grade }) {
    const score = row.querySelector('td.score');
    if (!score.querySelector('[name="score"], [name="scale_value"]')) {
      score.textContent = task.view.text;
      if (task.view.level) {
        score.dataset.gradeLevel = task.view.level;
      } else {
        delete score.dataset.gradeLevel;
      }
    }
    row.querySelectorAll('input[name="criterion"]').forEach((field) => {
      const index = [...row.querySelectorAll('td.criterion')].indexOf(field.closest('td'));
      field.defaultValue = task.criteria?.[index]?.text ?? '';
    });
    const scaleValue = row.querySelector('input[name="scale_value"]');
    if (scaleValue) {
      scaleValue.defaultValue = task.scale_value?.text ?? '';
    }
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
  // the window, and focuses its first field: its score, the level of its first criterion, or the
  // level of its scale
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
      target.querySelector('td > select, td > input:enabled').focus({ preventScroll: true });
    }
  }
}

const panel = document.getElementById('others');
const tabs = document.querySelector('.student_page .student_tabs');
if (panel && tabs) {
  // eslint-disable-next-line no-new -- the grades listen to their fields
  new TaskGrades(panel, tabs);
}
