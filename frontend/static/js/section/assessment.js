// Form of the assessment schemes of a section (section_assessment.html), in the Assessment tab of
// the settings of its page: a fieldset for the scheme of the section and one for each nested
// scheme of its tree (data-ref: s and the id of a stored scheme, or n and a number for a new one,
// n0 for a copy of the scheme of the section). The (+) of a row adds a component of tasks below
// it, copied from the template of the rows, and the (−) of a component that the professor added
// removes it, up to the maximum of components of a scheme (data-max-components), and keeping one
// in a nested scheme; the fields are named by the positions of their schemes and rows
// (breakdowns-N-components-M-weight, components-M-weight in the scheme of the section), so they
// follow the order of the page. The breakdown of a component is the score of each task, or a
// scheme, whose number of tasks is the one of its tree; Create a scheme adds a new nested scheme
// at the end, copied from its template, up to data-max-breakdowns. The schemes of other sections
// are read only (disabled), and Copy makes them a new scheme of the section, which takes their
// place in the components that the professor may change. The name of a scheme is checked while
// the professor types it (data-name-url). The total row of each scheme sums its tasks and its
// weights, which are invalid while they do not sum 100, a component counts at most its tasks, and
// one without tasks weighs nothing. The scale of the concepts hides while they weigh nothing, and
// its fields are disabled then, so the server keeps it as it is; its weights sum 100 too, and the
// points of each level never go below the ones of the level before it. Apply is enabled while the
// form is valid and changed. The server checks every field again, and the tree
import _ from '../i18n.js';

// Sum of the weights of the components, and of the dimensions of the concepts
const TOTAL_WEIGHT = 100;
// Fields of the points of the levels of the assessments of concepts, from the lowest
const LEVEL_FIELDS = ['level0_points', 'level1_points', 'level2_points', 'level3_points'];
// The prefix of the fields of a row: the one of its nested scheme, if any, and its position
const ROW_PREFIX = /^(?:breakdowns-(?:\d+|__scheme__)-)?components-(?:\d+|__index__)-/;
// The prefix of the fields of a nested scheme
const SCHEME_PREFIX = /^breakdowns-(?:\d+|__scheme__)-/;
// Attributes that have the names of the fields, and the selector of the elements that have them
const NAMING_ATTRIBUTES = ['name', 'id', 'for', 'aria-describedby'];
const NAMED = NAMING_ATTRIBUTES.map((name) => `[${name}]`).join(', ');
// The ref of a new scheme, and the one of a copy of the scheme of the section
const NEW_REF = /^n(\d+)$/;
const NEW_ROOT = 'n0';
// Most levels of nested schemes, which bound the sums of their tasks
const MAX_DEPTH = 3;
// Milliseconds without keys before the name of a scheme is checked, and the most that a check
// waits for the server
const NAME_DELAY = 400;
const NAME_TIMEOUT = 10000;

/**
 * Return the integer of the field, or 0 if it has none
 * @param {HTMLInputElement} field
 * @returns {number}
 */
function integerOf(field) {
  return Number.parseInt(field?.value, 10) || 0;
}

/**
 * Show the sum of the weights of the fields of the output, and make the last one invalid while
 * it is not TOTAL_WEIGHT, so the form cannot be sent
 * @param {HTMLOutputElement} output
 * @param {HTMLInputElement[]} fields
 */
function showSum(output, fields) {
  const total = fields.reduce((sum, field) => sum + integerOf(field), 0);
  const valid = total === TOTAL_WEIGHT;
  output.value = String(total);
  output.dataset.status = valid ? 'valid' : 'invalid';
  fields.at(-1)?.setCustomValidity(valid ? '' : output.dataset.error);
}

/**
 * Replace the prefix of the naming attributes of the elements
 * @param {Element[]} elements
 * @param {RegExp} pattern
 * @param {string} prefix
 */
function rename(elements, pattern, prefix) {
  elements.forEach((element) => {
    NAMING_ATTRIBUTES.filter((name) => element.hasAttribute(name)).forEach((name) => {
      element.setAttribute(name, element.getAttribute(name).replace(pattern, prefix));
    });
  });
}

/**
 * Return whether the professor may change the breakdown: it is in the page, in a scheme that is
 * not read only
 * @param {HTMLSelectElement} select
 * @returns {boolean}
 */
function editable(select) {
  const fieldset = select.closest('fieldset');
  return Boolean(fieldset) && !fieldset.disabled && !select.disabled;
}

class AssessmentFormManager {
  // The form of the schemes, HTMLFormElement
  form;

  // The row of a new component of tasks, and the fieldset of a new nested scheme,
  // HTMLTemplateElement
  rowTemplate;

  schemeTemplate;

  // The scale of the concepts, if the course has concepts, HTMLFieldSetElement
  scale;

  // Apply, HTMLButtonElement
  applyButton;

  // Most components of a scheme, and most nested schemes, number
  maxComponents;

  maxBreakdowns;

  // URL that tells whether a name of a scheme is free, string
  nameUrl;

  // The highest number of the refs of the new schemes, number
  newSchemes;

  // The timers and the requests of the checks of the names, by their fields, Map
  nameChecks = new Map();

  // The values of the form when the page loaded, string
  initialValues;

  constructor(form) {
    this.form = form;
    this.rowTemplate = form.querySelector('#component_template');
    this.schemeTemplate = form.querySelector('#breakdown_template');
    this.scale = form.querySelector('.concept_scale');
    this.applyButton = form.querySelector('.actions [type="submit"]');
    this.maxComponents = Number.parseInt(form.dataset.maxComponents, 10);
    this.maxBreakdowns = Number.parseInt(form.dataset.maxBreakdowns, 10);
    this.nameUrl = form.dataset.nameUrl;
    this.newSchemes = Math.max(0, ...this.fieldsets()
      .map((fieldset) => Number(NEW_REF.exec(fieldset.dataset.ref)?.[1] ?? 0)));
    this.form.querySelectorAll('.components_table button, legend button').forEach((button) => {
      button.hidden = false;
    });
    this.form.addEventListener('click', (event) => this.clicked(event));
    this.form.addEventListener('input', ({ target }) => this.typed(target));
    this.form.addEventListener('change', ({ target }) => this.changed(target));
    this.renumber();
    this.update();
    this.initialValues = this.values();
    this.updateApplyButton();
  }

  // The values of the form, as a text that tells whether they changed
  values() {
    return new URLSearchParams(new FormData(this.form)).toString();
  }

  // The fieldsets of the schemes, the one of the section first, HTMLFieldSetElement[]
  fieldsets() {
    return [...this.form.querySelectorAll(':scope > fieldset.scheme')];
  }

  // The fieldset of the scheme of the ref, or undefined
  fieldsetOf(ref) {
    return this.fieldsets().find((fieldset) => fieldset.dataset.ref === ref);
  }

  // The rows of the components of the scheme, in their order, HTMLTableRowElement[]
  static rows(fieldset) {
    return [...fieldset.querySelector('.components_table > tbody').rows];
  }

  // The breakdowns of the components of the page, and the one of the template of a row,
  // HTMLSelectElement[]
  selects() {
    return [...this.form.querySelectorAll(':scope > fieldset.scheme td.breakdown select'),
      this.rowTemplate.content.querySelector('td.breakdown select')];
  }

  // The (+) of a row adds a component of tasks below it, with its name focused, the (−) of a
  // component that the professor added removes it, focusing the row that takes its place, Copy
  // makes the scheme of another section a new one, and Remove removes a new nested scheme
  clicked({ target }) {
    const button = target.closest('button');
    const fieldset = button?.closest('fieldset.scheme');
    if (!fieldset || button.disabled) {
      return;
    }
    const row = button.closest('tr');
    if (button.classList.contains('add')) {
      this.addRow(fieldset, row);
    } else if (button.classList.contains('remove')) {
      const next = row.nextElementSibling ?? row.previousElementSibling;
      row.remove();
      this.renumber();
      this.updateLabels();
      next?.querySelector('button.remove, button.add')?.focus();
    } else if (button.classList.contains('copy')) {
      this.copy(fieldset);
    } else if (button.classList.contains('remove_scheme')) {
      this.removeScheme(fieldset);
    } else {
      return;
    }
    this.update();
  }

  // Adds a component of tasks below the row, if the scheme has room for it
  addRow(fieldset, row) {
    if (AssessmentFormManager.rows(fieldset).length >= this.maxComponents) {
      return;
    }
    const added = this.rowTemplate.content.firstElementChild.cloneNode(true);
    added.querySelectorAll('button').forEach((element) => { element.hidden = false; });
    added.querySelector(`td.breakdown option[value="${CSS.escape(fieldset.dataset.ref)}"]`)
      ?.remove();
    row.after(added);
    this.renumber();
    added.querySelector('.name input').focus();
  }

  // A breakdown that chose Create a scheme makes a new one; a name of a scheme is checked, and the
  // totals and Apply follow every change
  changed(target) {
    if (target.matches('td.breakdown select')) {
      if (target.value === 'new') {
        this.createScheme(target);
      }
      this.update();
    }
  }

  // The names of the schemes are checked while the professor types them, and the names of the
  // components name the nested schemes that break them down
  typed(target) {
    if (target.matches('.scheme_name input')) {
      this.scheduleNameCheck(target);
    }
    if (target.matches('.scheme_name input, td.name input')) {
      this.updateLabels();
    }
    this.update();
  }

  // Adds a new nested scheme at the end for the component of the breakdown, which chooses it, or
  // goes back to its choice if the page has the most nested schemes
  createScheme(select) {
    if (this.fieldsets().length - 1 >= this.maxBreakdowns) {
      select.value = select.dataset.previous ?? '';
      return;
    }
    this.newSchemes += 1;
    const ref = `n${this.newSchemes}`;
    const fieldset = this.schemeTemplate.content.firstElementChild.cloneNode(true);
    fieldset.dataset.ref = ref;
    fieldset.querySelector('input[name$="-ref"]').value = ref;
    fieldset.querySelectorAll('legend button, .components_table button').forEach((button) => {
      button.hidden = false;
    });
    this.rowTemplate.before(fieldset);
    this.addOption(ref);
    select.value = ref;
    this.renumber();
    this.updateLabels();
    fieldset.querySelector('.scheme_name input').focus();
  }

  // Adds the option of the nested scheme of the ref to the breakdowns of the other schemes,
  // before Create a scheme
  addOption(ref) {
    this.selects().filter((select) => select.closest('fieldset')?.dataset.ref !== ref)
      .forEach((select) => {
        const option = document.createElement('option');
        option.value = ref;
        option.dataset.taskTotal = '0';
        select.querySelector('option[value="new"]').before(option);
      });
  }

  // Removes a new nested scheme, and the breakdowns that chose it take the score of each task
  removeScheme(fieldset) {
    const { ref } = fieldset.dataset;
    fieldset.remove();
    this.selects().forEach((select) => {
      if (select.value === ref) {
        select.value = '';
      }
      select.querySelector(`option[value="${CSS.escape(ref)}"]`)?.remove();
    });
    this.renumber();
    this.updateLabels();
  }

  // Makes the scheme of another section a new scheme of this section, editable, without name, and
  // without the ids of the components, which are new too; a nested one takes the place of the
  // original in the breakdowns that the professor may change
  copy(fieldset) {
    const old = fieldset.dataset.ref;
    const root = fieldset.classList.contains('components');
    if (!root) {
      this.newSchemes += 1;
    }
    const ref = root ? NEW_ROOT : `n${this.newSchemes}`;
    fieldset.disabled = false;
    fieldset.dataset.ref = ref;
    fieldset.querySelector('input[name$="ref"]').value = ref;
    const name = fieldset.querySelector('.scheme_name input');
    name.value = '';
    this.showNameState(name, true, '');
    fieldset.querySelectorAll('.owner_note, .users_note, legend .copy').forEach((element) => {
      element.remove();
    });
    AssessmentFormManager.rows(fieldset).forEach((row) => {
      row.querySelectorAll('input[name$="component_id"]').forEach((input) => { input.value = ''; });
      row.querySelectorAll('[data-graded], td.breakdown select').forEach((element) => {
        element.disabled = false;
        element.removeAttribute('data-graded');
        element.removeAttribute('title');
      });
      row.querySelectorAll('.task_count input, .counted input').forEach((input) => {
        input.min = input.closest('.counted') ? '1' : '0';
      });
    });
    if (root) {
      this.scale?.removeAttribute('data-readonly');
    } else {
      this.addOption(ref);
      this.selects().filter((select) => editable(select) && select.value === old)
        .forEach((select) => { select.value = ref; });
    }
    this.renumber();
    this.updateLabels();
    name.focus();
  }

  // Numbers the rows and names the fields of the schemes and of their rows by their positions, so
  // the server reads them in the order of the page
  renumber() {
    let index = 0;
    this.fieldsets().forEach((fieldset) => {
      const nested = !fieldset.classList.contains('components');
      const prefix = nested ? `breakdowns-${index}-` : '';
      if (nested) {
        index += 1;
        const fields = [...fieldset.querySelectorAll(NAMED)];
        rename(fields.filter((element) => !element.closest('tbody')), SCHEME_PREFIX, prefix);
      }
      const rows = AssessmentFormManager.rows(fieldset);
      rows.forEach((row, position) => {
        row.querySelector('.position').textContent = String(position + 1);
        rename([...row.querySelectorAll(NAMED)], ROW_PREFIX, `${prefix}components-${position}-`);
      });
      const full = rows.length >= this.maxComponents;
      fieldset.querySelectorAll('tbody button.add').forEach((button) => { button.disabled = full; });
      // A nested scheme keeps a component
      fieldset.querySelectorAll('tbody button.remove:not([data-graded])').forEach((button) => {
        button.disabled = nested && rows.length <= 1;
      });
    });
  }

  // The name of each nested scheme, or else the names of the components that it breaks down,
  // labels its fieldset and its options in the breakdowns
  updateLabels() {
    this.fieldsets().slice(1).forEach((fieldset) => {
      const { ref } = fieldset.dataset;
      const parents = this.selects().filter((select) => select.value === ref)
        .map((select) => select.closest('tr')?.querySelector('td.name input')?.value.trim())
        .filter(Boolean);
      const component = parents.join(', ') || _('a new component');
      const title = _('Breakdown of %(component)s', { component });
      fieldset.querySelector('legend .title').textContent = title;
      const label = fieldset.querySelector('.scheme_name input').value.trim() || title;
      this.selects().forEach((select) => {
        const option = select.querySelector(`option[value="${CSS.escape(ref)}"]`);
        if (option) {
          option.textContent = label;
        }
      });
    });
  }

  // Checks the name of a scheme after a pause: it must not be the name of another scheme of the
  // page, nor of a stored one (the server answers)
  scheduleNameCheck(field) {
    const check = this.nameChecks.get(field);
    clearTimeout(check?.timer);
    check?.controller.abort();
    const controller = new AbortController();
    const timer = setTimeout(() => this.checkName(field, controller), NAME_DELAY);
    this.nameChecks.set(field, { timer, controller });
  }

  async checkName(field, controller) {
    const name = field.value.trim();
    const others = [...this.form.querySelectorAll('.scheme_name input')]
      .filter((other) => other !== field && !other.disabled
        && other.value.trim().toLowerCase() === name.toLowerCase());
    if (name && others.length) {
      this.showNameState(field, false, _('Another assessment scheme has this name.'));
      return;
    }
    if (!name) {
      this.showNameState(field, true, '');
      return;
    }
    const { ref } = field.closest('fieldset.scheme').dataset;
    const url = `${this.nameUrl}?${new URLSearchParams({ name, ref })}`;
    const timeout = setTimeout(() => controller.abort(), NAME_TIMEOUT);
    try {
      const response = await fetch(url, { signal: controller.signal });
      const answer = response.ok ? await response.json() : null;
      if (answer && typeof answer.available === 'boolean') {
        this.showNameState(field, answer.available, String(answer.error ?? ''));
      }
    } catch {
      // The server checks the name again when the form is sent
    } finally {
      clearTimeout(timeout);
    }
  }

  // Shows whether the name of the field is free, with the error below it, or else the hint
  showNameState(field, available, error) {
    const hint = field.closest('.scheme_name').querySelector('.name_hint');
    hint.textContent = available ? hint.dataset.hint : error;
    hint.dataset.status = available ? 'valid' : 'invalid';
    field.setAttribute('aria-invalid', String(!available));
    field.setCustomValidity(available ? '' : error);
    this.updateApplyButton();
  }

  // The number of tasks of the tree of the nested scheme of the ref: the one of its fieldset, or
  // else the one of its option, bounded by MAX_DEPTH levels
  taskTotal(ref, depth = 0) {
    const fieldset = this.fieldsetOf(ref);
    if (!fieldset) {
      const option = this.form.querySelector(`td.breakdown option[value="${CSS.escape(ref)}"]`);
      return Number.parseInt(option?.dataset.taskTotal, 10) || 0;
    }
    if (depth > MAX_DEPTH) {
      return 0;
    }
    return AssessmentFormManager.rows(fieldset).reduce((sum, row) => {
      const select = row.querySelector('td.breakdown select');
      if (select?.value && select.value !== 'new') {
        return sum + this.taskTotal(select.value, depth + 1);
      }
      return sum + integerOf(row.querySelector('.task_count input'));
    }, 0);
  }

  // The kind of each component that the professor added follows its breakdown, and the totals,
  // the rules between the fields, the scale of the concepts, the Copy buttons, and Apply follow
  // the fields
  update() {
    this.fieldsets().forEach((fieldset) => this.updateScheme(fieldset));
    this.selects().forEach((select) => { select.dataset.previous = select.value; });
    this.updateScale();
    this.updateCopies();
    this.updateApplyButton();
  }

  // The total row of the scheme sums its tasks and its weights; a component of a scheme has the
  // tasks of its tree, read only, a component of tasks counts at most its tasks, and one without
  // tasks weighs nothing
  updateScheme(fieldset) {
    const rows = AssessmentFormManager.rows(fieldset);
    const weightTotal = fieldset.querySelector('tfoot .weight_total');
    let tasks = 0;
    rows.forEach((row) => {
      const count = row.querySelector('.task_count input');
      const counted = row.querySelector('.counted input');
      const select = row.querySelector('td.breakdown select');
      const weight = row.querySelector('.weight input');
      let number = Number.parseInt(row.dataset.count, 10) || 0;
      let known = 'count' in row.dataset;
      if (select) {
        const scheme = Boolean(select.value) && select.value !== 'new';
        row.dataset.kind = scheme ? 'scheme' : 'tasks';
        [count, counted].forEach((field) => {
          field.hidden = scheme;
          field.disabled = scheme;
        });
        const total = row.querySelector('.task_count output');
        total.hidden = !scheme;
        number = scheme ? this.taskTotal(select.value) : integerOf(count);
        total.value = String(number);
        known = scheme || count.value !== '';
        counted.max = String(Math.max(number, 1));
      }
      tasks += number;
      const empty = known && number === 0 && integerOf(weight) > 0;
      weight.setCustomValidity(empty ? weightTotal.dataset.emptyError : '');
    });
    fieldset.querySelector('tfoot .task_total').value = String(tasks);
    showSum(weightTotal, rows.map((row) => row.querySelector('.weight input')));
  }

  // The scale of the concepts shows while they weigh, or their weight is not a number yet, and
  // is editable with the scheme of the section. Its weights sum 100, and each level has at least
  // the points of the level before it, and the top one more than 0
  updateScale() {
    if (!this.scale) {
      return;
    }
    const conceptsRow = this.form.querySelector('fieldset.components tr[data-kind="concepts"]');
    const weight = conceptsRow.querySelector('.weight input').value;
    this.scale.hidden = weight !== '' && Number.parseInt(weight, 10) === 0;
    this.scale.disabled = this.scale.hidden || this.scale.hasAttribute('data-readonly');
    const output = this.scale.querySelector('.weight_sum output');
    showSum(output, output.htmlFor.value.split(' ').map((id) => document.getElementById(id)));
    const levels = LEVEL_FIELDS.map((name) => this.form.elements[name]);
    levels.slice(1).forEach((field, index) => {
      const lower = integerOf(levels[index]);
      field.min = String(field === levels.at(-1) ? Math.max(lower, 1) : lower);
    });
  }

  // The scheme of the section shown read only may be copied, and a nested one while a component
  // that the professor may change breaks down with it, which takes the copy
  updateCopies() {
    this.fieldsets().filter((fieldset) => fieldset.disabled).forEach((fieldset) => {
      const button = fieldset.querySelector('legend .copy');
      if (button && !fieldset.classList.contains('components')) {
        button.hidden = !this.selects().some((select) => editable(select)
          && select.value === fieldset.dataset.ref);
      }
    });
  }

  // Apply is enabled while the form is valid and its values changed
  updateApplyButton() {
    if (this.initialValues !== undefined) {
      this.applyButton.disabled = this.values() === this.initialValues
        || !this.form.checkValidity();
    }
  }
}

// Shows the scheme of the list of the schemes with a name when the professor chooses it, and asks
// before a section uses another scheme
function setUpSchemeChoice() {
  const choice = document.querySelector('#scheme_choice');
  if (choice) {
    choice.querySelector('.show_scheme').hidden = true;
    choice.elements.scheme.addEventListener('change', () => choice.requestSubmit());
  }
  document.querySelector('#scheme_use')?.addEventListener('submit', (event) => {
    // eslint-disable-next-line no-alert -- a native dialog is enough for a rare action
    if (!window.confirm(event.submitter?.dataset.confirm ?? '')) {
      event.preventDefault();
    }
  });
}

const form = document.querySelector('#assessment_form');
if (form) {
  // eslint-disable-next-line no-new -- the manager lives in the listeners of the form
  new AssessmentFormManager(form);
}
setUpSchemeChoice();
