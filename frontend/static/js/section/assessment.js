// Form of the assessment schemes of a section (section_assessment.html), in the Assessment tab of
// its page: a fieldset for the scheme of the section and one for each nested scheme of its tree
// (data-ref: s and the id of a stored scheme, or n and a number for a new one, n0 for a copy of the
// scheme of the section). The (+) of a row adds a component of tasks below it, copied from the
// template of the rows, the duplicate button of a component that the professor added, a copy of it
// without its name and description, and the (−) of a component that the professor added removes it,
// up to the maximum of components of a scheme (data-max-components), and keeping one in a nested
// scheme; the fields are named by the positions of their schemes and rows
// (breakdowns-N-components-M-weight, components-M-weight in the scheme of the section), so they
// follow the order of the page. The breakdown of a component is the score of each task (its direct
// grade), a scale of levels or a rubric (rubric-fieldsets.js, whose fieldsets follow the ones of
// the schemes), or a scheme, whose number of tasks is the one of its tree; Create a scheme adds a
// new nested scheme after the other ones, copied from its template, up to data-max-breakdowns. The
// schemes of other sections are read only (disabled), and Copy makes them a new scheme of the
// section, which takes their place in the components that the professor may change. In a section
// whose course somebody coordinates (#176), its professors only read the form, which has no Apply,
// and the coordinator may apply it unchanged while other sections have another assessment
// (data-unapplied). The components that the coordinator left out of the team (the box of their
// rows in the scheme of the sections) may have another breakdown in the section, editable for its
// professors, whose title comes from the server (data-own-title). The name of a
// scheme, rubric, or scale is checked while the professor types it (data-name-url). The total row
// of each scheme sums its tasks and its weights, which are invalid while they do not sum 100, a
// component counts at most its tasks, and one without tasks weighs nothing. The breakdown of the
// concepts is a rubric, the one of VygOJ by default (data-default). Apply is enabled while the form
// is valid and changed. The fieldsets are titled by their type and name, and collapse as the ones
// of every page (fieldset-toggles.js). The server checks every field again, and the tree
import _ from '../i18n.js';
import setExpanded from '../fieldset-toggles.js';
import {
  NAMED, addOptions, copyOf, editable, integerOf, labelOptions, rename, showSum, showTitle,
  titleName,
} from './form-tables.js';
import RubricFieldsets from './rubric-fieldsets.js';

// The prefix of the fields of a row: the one of its nested scheme, if any, and its position
const ROW_PREFIX = /^(?:breakdowns-(?:\d+|__scheme__)-)?components-(?:\d+|__index__)-/;
// The prefix of the fields of a nested scheme
const SCHEME_PREFIX = /^breakdowns-(?:\d+|__scheme__)-/;
// The ref of a scheme, of a new scheme, and the one of a copy of the scheme of the section
const SCHEME_REF = /^[sn]\d+$/;
const NEW_REF = /^n(\d+)$/;
const NEW_ROOT = 'n0';
// The fields of the names of the schemes, rubrics, and scales, and their paragraphs
const NAME_PARAGRAPHS = '.scheme_name, .rubric_name, .scale_name';
const NAME_FIELDS = NAME_PARAGRAPHS.split(', ').map((selector) => `${selector} input`).join(', ');
// Most levels of nested schemes, which bound the sums of their tasks
const MAX_DEPTH = 3;
// Milliseconds without keys before the name of a scheme is checked, and the most that a check
// waits for the server
const NAME_DELAY = 400;
const NAME_TIMEOUT = 10000;

class AssessmentFormManager {
  // The form of the schemes, HTMLFormElement
  form;

  // The row of a new component of tasks, and the fieldset of a new nested scheme,
  // HTMLTemplateElement
  rowTemplate;

  schemeTemplate;

  // Apply, HTMLButtonElement, or null for who only reads the form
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

  // The fieldsets of the rubrics and of the scales of levels, RubricFieldsets
  rubrics;

  constructor(form) {
    this.form = form;
    this.rowTemplate = form.querySelector('#component_template');
    this.schemeTemplate = form.querySelector('#breakdown_template');
    this.applyButton = form.querySelector('.actions [type="submit"]');
    this.maxComponents = Number.parseInt(form.dataset.maxComponents, 10);
    this.maxBreakdowns = Number.parseInt(form.dataset.maxBreakdowns, 10);
    this.nameUrl = form.dataset.nameUrl;
    this.newSchemes = Math.max(0, ...this.fieldsets()
      .map((fieldset) => Number(NEW_REF.exec(fieldset.dataset.ref)?.[1] ?? 0)));
    if (this.applyButton) {
      this.form.querySelectorAll('.components_table button, legend button, .add_component').forEach((button) => {
        button.hidden = false;
      });
    }
    this.form.addEventListener('click', (event) => this.clicked(event));
    this.form.addEventListener('input', ({ target }) => this.typed(target));
    this.form.addEventListener('change', ({ target }) => this.changed(target));
    this.rubrics = new RubricFieldsets(form, this);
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

  // The (+) of a row adds a component of tasks below it, with its name focused, and so does the
  // button below the table of a section without a repo, after its last one, the duplicate
  // button of a component that the professor added, a copy of it, and the (−) of such a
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
    } else if (button.classList.contains('add_component')) {
      this.addRow(fieldset, AssessmentFormManager.rows(fieldset).at(-1));
    } else if (button.classList.contains('duplicate')) {
      this.duplicateRow(fieldset, row);
    } else if (button.classList.contains('remove')) {
      const next = row.nextElementSibling ?? row.previousElementSibling;
      row.remove();
      this.renumber();
      this.updateLabels();
      (next.hidden ? fieldset.querySelector('.add_component')
        : next.querySelector('button.remove, button.add'))?.focus();
    } else if (button.classList.contains('copy')) {
      this.copy(fieldset);
    } else if (button.classList.contains('remove_scheme')) {
      this.removeScheme(fieldset);
    } else {
      return;
    }
    this.update();
  }

  // Adds a component of tasks below the row, if the scheme has room for it. Returns its row, or
  // null
  addRow(fieldset, row) {
    if (AssessmentFormManager.rows(fieldset).length >= this.maxComponents) {
      return null;
    }
    const added = copyOf(this.rowTemplate);
    added.querySelector(`td.breakdown option[value="${CSS.escape(fieldset.dataset.ref)}"]`)
      ?.remove();
    // Only the components of the scheme of the sections may be out of the team
    if (!fieldset.classList.contains('components')) {
      added.querySelector('td.in_team')?.remove();
    }
    row.after(added);
    this.renumber();
    added.querySelector('.name input').focus();
    return added;
  }

  // Adds a copy of the component below its row, a new one with its number of tasks, the ones that
  // count, its breakdown, its weight, and its box, but without its name and description. A scheme
  // breaks down only one component, so the copy of its component takes only the weight and the box
  duplicateRow(fieldset, row) {
    const added = this.addRow(fieldset, row);
    if (!added) {
      return;
    }
    const scheme = SCHEME_REF.test(row.querySelector('td.breakdown select').value);
    const cells = scheme ? ['weight'] : ['task_count', 'counted', 'breakdown', 'weight'];
    cells.map((name) => `td.${name} :is(input, select)`).forEach((selector) => {
      added.querySelector(selector).value = row.querySelector(selector).value;
    });
    const box = added.querySelector('td.in_team input');
    if (box) {
      box.checked = row.querySelector('td.in_team input').checked;
    }
    this.updateLabels();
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

  // The names of the schemes, rubrics, and scales are checked while the professor types them,
  // and the names of the components and of the criteria name the nested schemes, rubrics, and
  // scales that they choose
  typed(target) {
    if (target.matches(NAME_FIELDS)) {
      this.scheduleNameCheck(target);
    }
    if (target.matches(`${NAME_FIELDS}, td.name input`)) {
      this.updateLabels();
    }
    this.update();
  }

  // Adds a new nested scheme after the other schemes for the component of the breakdown, which
  // chooses it, or goes back to its choice if the page has the most nested schemes
  createScheme(select) {
    if (this.fieldsets().length - 1 >= this.maxBreakdowns) {
      select.value = select.dataset.previous ?? '';
      return;
    }
    this.newSchemes += 1;
    const ref = `n${this.newSchemes}`;
    const fieldset = copyOf(this.schemeTemplate);
    fieldset.dataset.ref = ref;
    fieldset.querySelector('input[name$="-ref"]').value = ref;
    (this.form.querySelector(':scope > fieldset:is(.rubric, .scale)') ?? this.rowTemplate)
      .before(fieldset);
    this.addOption(ref);
    select.value = ref;
    this.renumber();
    this.updateLabels();
    fieldset.querySelector('.scheme_name input').focus();
  }

  // Adds the option of the nested scheme of the ref to the breakdowns of the other schemes,
  // before Create a scheme
  addOption(ref) {
    addOptions(
      this.selects().filter((select) => select.closest('fieldset')?.dataset.ref !== ref),
      ref,
      'new',
    ).forEach((option) => { option.dataset.taskTotal = '0'; });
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
    setExpanded(fieldset, true);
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
      row.querySelectorAll('[data-locked]').forEach((element) => {
        element.removeAttribute('data-locked');
        element.removeAttribute('title');
      });
      row.querySelectorAll('.task_count input, .counted input').forEach((input) => {
        input.min = input.closest('.counted') ? '1' : '0';
      });
    });
    // The exercises and concepts that weigh in the scheme of a section with a repo weigh nothing
    // in one without it
    if (fieldset.querySelector('.add_component')) {
      fieldset.querySelectorAll('tr:is([data-kind="exercises"], [data-kind="concepts"])').forEach((row) => {
        row.hidden = true;
        row.querySelector('.weight input').value = '0';
      });
    }
    if (!root) {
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
      // The exercises and concepts of a section without a repo are sent, but not shown
      const shown = rows.filter((row) => !row.hidden);
      rows.forEach((row, position) => {
        row.querySelector('.position').textContent = String(shown.indexOf(row) + 1);
        rename([...row.querySelectorAll(NAMED)], ROW_PREFIX, `${prefix}components-${position}-`);
      });
      const full = rows.length >= this.maxComponents;
      fieldset.querySelectorAll('tbody :is(button.add, button.duplicate), .add_component').forEach((button) => {
        button.disabled = full;
      });
      // A nested scheme keeps a component
      fieldset.querySelectorAll('tbody button.remove:not([data-graded])').forEach((button) => {
        button.disabled = nested && rows.length <= 1;
      });
    });
    this.rubrics?.renumber();
  }

  // The type and the name of each scheme title its fieldset, or else, in a nested one, the
  // component that it breaks down, a title that labels its options in the breakdowns then
  updateLabels() {
    const [root, ...nested] = this.fieldsets();
    const rootName = root.querySelector('.scheme_name input').value.trim();
    showTitle(root, rootName ? _('Scheme of %(name)s', { name: rootName })
      : root.querySelector('legend .title').dataset.untitled);
    nested.forEach((fieldset) => {
      const { ref } = fieldset.dataset;
      const parents = this.selects().filter((select) => select.value === ref)
        .map((select) => select.closest('tr')?.querySelector('td.name input')?.value.trim())
        .filter(Boolean);
      const ownName = fieldset.querySelector('.scheme_name input').value.trim();
      const name = titleName(ownName, parents);
      const title = fieldset.dataset.ownTitle
        ?? (name ? _('Scheme of %(name)s', { name }) : _('New scheme'));
      showTitle(fieldset, title, parents);
      labelOptions(this.selects(), ref, ownName || title);
    });
    this.rubrics.updateLabels();
  }

  // Checks the name of a scheme, rubric, or scale after a pause: it must not be the name of
  // another one of its kind in the page, nor of a stored one (the server answers)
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
    const paragraph = field.closest(NAME_PARAGRAPHS);
    const others = [...this.form.querySelectorAll(`.${paragraph.className} input`)]
      .filter((other) => other !== field && editable(other)
        && other.value.trim().toLowerCase() === name.toLowerCase());
    if (name && others.length) {
      this.showNameState(field, false, paragraph.querySelector('.name_hint').dataset.taken);
      return;
    }
    if (!name) {
      this.showNameState(field, true, '');
      return;
    }
    const { ref } = paragraph.closest('fieldset').dataset;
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
    const hint = field.closest(NAME_PARAGRAPHS).querySelector('.name_hint');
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
      if (SCHEME_REF.test(select?.value ?? '')) {
        return sum + this.taskTotal(select.value, depth + 1);
      }
      return sum + integerOf(row.querySelector('.task_count input'));
    }, 0);
  }

  // The kind of each component that the professor added follows its breakdown, and the totals,
  // the rules between the fields, the Copy buttons, and Apply follow the fields
  update() {
    this.fieldsets().forEach((fieldset) => this.updateScheme(fieldset));
    this.selects().forEach((select) => { select.dataset.previous = select.value; });
    this.rubrics.update();
    this.updateCopies();
    this.updateApplyButton();
  }

  // The total row of the scheme sums its tasks and its weights; a component of a scheme has the
  // tasks of its tree, read only, a component of tasks counts at most its tasks, and one without
  // tasks weighs nothing
  updateScheme(fieldset) {
    const rows = AssessmentFormManager.rows(fieldset);
    const weightTotal = fieldset.querySelector('tfoot .weight_total');
    // The error of the weight of each component, before the one of the sum
    const errors = [];
    let tasks = 0;
    rows.forEach((row) => {
      const count = row.querySelector('.task_count input');
      const counted = row.querySelector('.counted input');
      const select = row.querySelector('td.breakdown select');
      const weight = row.querySelector('.weight input');
      let number = Number.parseInt(row.dataset.count, 10) || 0;
      let known = 'count' in row.dataset;
      // The components of the catalog have no field of their tasks
      if (count) {
        const scheme = SCHEME_REF.test(select.value);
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
      errors.push(empty ? weightTotal.dataset.emptyError : '');
    });
    fieldset.querySelector('tfoot .task_total').value = String(tasks);
    showSum(weightTotal, rows.map((row) => row.querySelector('.weight input')), errors);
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

  // Apply is enabled while the form is valid and its values changed, or other sections of the team
  // do not have them yet. checkValidity() would expand the collapsed fieldsets with fields that are
  // not valid (fieldset-toggles.js)
  updateApplyButton() {
    if (this.applyButton && this.initialValues !== undefined) {
      const applied = !('unapplied' in this.form.dataset);
      this.applyButton.disabled = (applied && this.values() === this.initialValues)
        || this.form.matches(':invalid');
    }
  }
}

// Shows the scheme of the list of the schemes with a name when the professor chooses it
function setUpSchemeChoice() {
  const choice = document.querySelector('#scheme_choice');
  if (choice) {
    choice.querySelector('.show_scheme').hidden = true;
    choice.elements.scheme.addEventListener('change', () => choice.requestSubmit());
  }
}

const form = document.querySelector('#assessment_form');
if (form) {
  // eslint-disable-next-line no-new -- the manager lives in the listeners of the form
  new AssessmentFormManager(form);
}
setUpSchemeChoice();
