// The rubrics and the scales of levels of the form of the assessment schemes of a section
// (section_assessment.html, #229), after the fieldsets of the schemes (assessment.js): a fieldset
// for each rubric, with its criteria in a table (data-ref: r and the id of a stored one, or rn and
// a number for a new one), and one for each scale, with its levels in a table (l and its id, or
// ln and a number). The breakdown of a component of tasks chooses a scale or a rubric, and the one
// of the concepts a rubric, the one of VygOJ by default (data-default): Create a
// rubric adds a new one, before the scales, up to data-max-rubrics; the scale of a criterion
// chooses a scale too, and Create a scale of both adds a new one at the end, up to
// data-max-scales, discrete unless its Continuous scale box is checked. The (+) of a row adds
// a criterion or a level below it, and its (−) removes it, from one criterion and MIN_LEVELS levels
// up to data-max-criteria and data-max-levels; the fields are named by the positions of their
// fieldsets and rows (rubrics-N-criteria-M-weight, scales-N-levels-M-value). The weights of the
// criteria of a rubric sum 100, and the values of the levels of a scale go up from a level to the
// next one, the first one 0 in a continuous scale. The ones of other sections are read only
// (disabled), and so are the criteria and levels of the ones that graded tasks already
// (data-locked), with Copy, which adds an editable copy after them, which takes their place in
// the breakdowns and the criteria that the professor may change. Remove removes a new one. The
// fieldsets of the rubrics and of the scales are titled by their type and name, or by the first of
// the components and of the criteria that choose them, as their options, while they have no name.
// The server checks every field again
import _ from '../i18n.js';
import setExpanded from '../fieldset-toggles.js';
import {
  NAMED, addOptions, copyOf, editable, labelOptions, rename, showSum, showTitle, titleName,
} from './form-tables.js';

// Fewest levels of a scale, and the least step between the values of two levels
const MIN_LEVELS = 2;
const VALUE_STEP = 0.01;
// Highest value of a level
const MAX_VALUE = 100;
// The kinds of the items of the fieldsets: their class, the prefix of their fields and of the
// fields of their rows, the name of their rows, the pattern of the refs of the new ones, the value
// of the options that create one, the selectors of the selects that choose them and of the names
// of the rows that choose them, and the fewest rows that they keep
const KINDS = {
  rubric: {
    prefix: /^rubrics-(?:\d+|__rubric__)-/,
    rowPrefix: /^rubrics-(?:\d+|__rubric__)-criteria-(?:\d+|__index__)-/,
    rows: 'criteria',
    newRef: /^rn(\d+)$/,
    create: 'new_rubric',
    selects: 'td.breakdown select',
    minRows: 1,
  },
  scale: {
    prefix: /^scales-(?:\d+|__scale__)-/,
    rowPrefix: /^scales-(?:\d+|__scale__)-levels-(?:\d+|__index__)-/,
    rows: 'levels',
    newRef: /^ln(\d+)$/,
    create: 'new_scale',
    selects: 'td.scale select, td.breakdown select',
    minRows: MIN_LEVELS,
  },
};

/**
 * Return the name of the row (a component or a criterion) of the select, or an empty string: the
 * one that the professor types, or the one of a component of the catalog
 * @param {HTMLSelectElement} select
 * @returns {string}
 */
function rowName(select) {
  const cell = select.closest('tr')?.querySelector('td.name');
  return (cell?.querySelector('input')?.value ?? cell?.textContent ?? '').trim();
}

/**
 * Return the number of the value of the field, or NaN
 * @param {HTMLInputElement} field
 * @returns {number}
 */
function numberOf(field) {
  return field.value === '' ? Number.NaN : Number(field.value);
}

export default class RubricFieldsets {
  // The form of the schemes, HTMLFormElement
  form;

  // The manager of the form, AssessmentFormManager of assessment.js, which updates the schemes,
  // the names, and Apply
  manager;

  // The templates of a new rubric, scale, criterion, and level, HTMLTemplateElement
  templates;

  // Most rubrics, scales, criteria of a rubric, and levels of a scale, numbers by kind
  maxItems;

  maxRows;

  // The highest number of the refs of the new rubrics and scales, numbers by kind
  newItems;

  constructor(form, manager) {
    this.form = form;
    this.manager = manager;
    this.templates = Object.fromEntries(['rubric', 'scale', 'criterion', 'level']
      .map((name) => [name, form.querySelector(`#${name}_template`)]));
    const { dataset } = form;
    this.maxItems = { rubric: Number(dataset.maxRubrics), scale: Number(dataset.maxScales) };
    this.maxRows = { rubric: Number(dataset.maxCriteria), scale: Number(dataset.maxLevels) };
    this.newItems = Object.fromEntries(Object.entries(KINDS).map(([kind, { newRef }]) => [kind,
      Math.max(0, ...this.fieldsets(kind).map((fieldset) => Number(
        newRef.exec(fieldset.dataset.ref)?.[1] ?? 0,
      )))]));
    // Who only reads the form has no Apply, nor the buttons that change it
    if (manager.applyButton) {
      form.querySelectorAll('.criteria_table button, .levels_table button').forEach((button) => {
        button.hidden = false;
      });
    }
    form.addEventListener('click', (event) => this.clicked(event));
    form.addEventListener('change', ({ target }) => this.changed(target));
  }

  // The fieldsets of the rubrics or of the scales (kind), HTMLFieldSetElement[]
  fieldsets(kind) {
    return [...this.form.querySelectorAll(`:scope > fieldset.${kind}`)];
  }

  // The rows of the table of a fieldset, HTMLTableRowElement[]
  static rows(fieldset) {
    return [...fieldset.querySelector('table > tbody').rows];
  }

  // The selects that choose rubrics or scales (kind): the breakdowns of the components, and the
  // scales of the criteria for scales, in the page and in the templates, which new rows and
  // fieldsets copy, HTMLSelectElement[]
  selects(kind) {
    const breakdowns = this.manager.selects();
    if (kind === 'rubric') {
      return breakdowns;
    }
    return [...breakdowns, ...this.form.querySelectorAll(':scope > fieldset td.scale select'),
      ...['rubric', 'criterion'].map((name) => this.templates[name].content
        .querySelector('td.scale select'))];
  }

  // The (+) of a row adds a row below it, with its name focused, the (−) removes it, focusing the
  // row that takes its place, Copy adds an editable copy of the fieldset, and Remove removes a new
  // fieldset
  clicked({ target }) {
    const button = target.closest('button');
    const fieldset = button?.closest('fieldset.rubric, fieldset.scale');
    if (!fieldset || button.disabled) {
      return;
    }
    const kind = fieldset.classList.contains('rubric') ? 'rubric' : 'scale';
    const row = button.closest('tr');
    if (button.classList.contains('add')) {
      if (RubricFieldsets.rows(fieldset).length >= this.maxRows[kind]) {
        return;
      }
      const added = copyOf(this.templates[kind === 'rubric' ? 'criterion' : 'level']);
      row.after(added);
      this.renumber();
      added.querySelector('.name input').focus();
    } else if (button.classList.contains('remove')) {
      const next = row.nextElementSibling ?? row.previousElementSibling;
      row.remove();
      this.renumber();
      next?.querySelector('button.remove, button.add')?.focus();
    } else if (button.classList.contains('copy')) {
      this.copy(fieldset, kind);
    } else if (button.classList.contains('remove_item')) {
      this.remove(fieldset, kind);
    } else {
      return;
    }
    this.manager.updateLabels();
    this.manager.update();
  }

  // A breakdown that chose Create a rubric, or a breakdown or a scale of a criterion that chose
  // Create a scale, makes a new one; the kind of a scale changes the rules of its values
  changed(target) {
    if (target.matches(KINDS.rubric.selects) && target.value === KINDS.rubric.create) {
      this.create('rubric', target);
    } else if (target.matches(KINDS.scale.selects)) {
      if (target.value === KINDS.scale.create) {
        this.create('scale', target);
      }
    } else if (!target.matches('.scale_kind input')) {
      return;
    }
    this.manager.updateLabels();
    this.manager.update();
  }

  // Adds a new rubric or scale (kind) for the select, which chooses it, or goes back to its choice
  // if the page has the most of them: a rubric before the scales, a scale at the end
  create(kind, select) {
    if (this.fieldsets(kind).length >= this.maxItems[kind]) {
      select.value = select.dataset.previous ?? '';
      return;
    }
    const fieldset = this.newFieldset(kind, copyOf(this.templates[kind]));
    const next = kind === 'rubric' ? this.fieldsets('scale')[0] : undefined;
    (next ?? this.form.querySelector('#component_template')).before(fieldset);
    select.value = fieldset.dataset.ref;
    this.renumber();
    fieldset.querySelector('p[class$="_name"] input').focus();
  }

  // Gives the fieldset the ref of a new rubric or scale (kind), and adds its option to the selects
  newFieldset(kind, fieldset) {
    this.newItems[kind] += 1;
    const ref = `${kind === 'rubric' ? 'r' : 'l'}n${this.newItems[kind]}`;
    fieldset.dataset.ref = ref;
    fieldset.querySelector('input[name$="-ref"]').value = ref;
    addOptions(
      this.selects(kind).filter((select) => !select.closest(`fieldset[data-ref="${ref}"]`)),
      ref,
      KINDS[kind].create,
    );
    return fieldset;
  }

  // Removes a new rubric or scale, and the selects that chose it go back to the direct grade, to
  // the rubric of VygOJ for the concepts, or to no scale
  remove(fieldset, kind) {
    const { ref } = fieldset.dataset;
    fieldset.remove();
    this.selects(kind).forEach((select) => {
      if (select.value === ref) {
        select.value = select.dataset.default ?? '';
      }
      select.querySelector(`option[value="${CSS.escape(ref)}"]`)?.remove();
    });
    this.renumber();
  }

  // Adds an editable copy of a rubric or scale of another section, or of one that graded tasks
  // already, after it: a new one of this section, without name, which takes its place in the
  // selects that the professor may change
  copy(fieldset, kind) {
    const old = fieldset.dataset.ref;
    const copy = this.newFieldset(kind, fieldset.cloneNode(true));
    copy.disabled = false;
    setExpanded(copy, true);
    copy.removeAttribute('data-locked');
    copy.querySelectorAll(':disabled').forEach((control) => { control.disabled = false; });
    copy.querySelectorAll('.owner_note, .users_note, .locked_note, legend .copy')
      .forEach((element) => element.remove());
    const remove = this.templates[kind].content.querySelector('legend .remove_item')
      .cloneNode(true);
    remove.hidden = false;
    copy.querySelector('legend').append(remove);
    copy.querySelectorAll('button').forEach((button) => { button.hidden = false; });
    const name = copy.querySelector('p[class$="_name"] input');
    name.value = '';
    this.manager.showNameState(name, true, '');
    fieldset.after(copy);
    this.selects(kind).filter((select) => editable(select) && select.value === old)
      .forEach((select) => { select.value = copy.dataset.ref; });
    this.renumber();
    name.focus();
  }

  // Numbers the rows and names the fields of the fieldsets and of their rows by their positions,
  // so the server reads them in the order of the page; a fieldset that graded tasks keeps its rows
  renumber() {
    Object.entries(KINDS).forEach(([kind, {
      prefix, rowPrefix, rows: rowsName, minRows,
    }]) => {
      this.fieldsets(kind).forEach((fieldset, index) => {
        const fieldsetPrefix = `${kind}s-${index}-`;
        rename(
          [...fieldset.querySelectorAll(NAMED)].filter((element) => !element.closest('tbody')),
          prefix,
          fieldsetPrefix,
        );
        const rows = RubricFieldsets.rows(fieldset);
        rows.forEach((row, position) => {
          row.querySelector('.position').textContent = String(position + 1);
          rename(
            [...row.querySelectorAll(NAMED)],
            rowPrefix,
            `${fieldsetPrefix}${rowsName}-${position}-`,
          );
        });
        if (!fieldset.hasAttribute('data-locked')) {
          fieldset.querySelectorAll('tbody button.add').forEach((button) => {
            button.disabled = rows.length >= this.maxRows[kind];
          });
          fieldset.querySelectorAll('tbody button.remove').forEach((button) => {
            button.disabled = rows.length <= minRows;
          });
        }
        const total = fieldset.querySelector('tfoot .row_total');
        total.value = String(rows.length);
      });
    });
  }

  // The fieldset of each rubric or scale is titled by its type and its name, or by the components
  // or criteria that choose it while it has no name, a title that labels its options then
  updateLabels() {
    Object.keys(KINDS).forEach((kind) => {
      this.fieldsets(kind).forEach((fieldset) => {
        const { ref } = fieldset.dataset;
        const selects = this.selects(kind);
        const uses = selects.filter((select) => select.value === ref).map(rowName)
          .filter(Boolean);
        const ownName = fieldset.querySelector('p[class$="_name"] input').value.trim();
        const name = titleName(ownName, uses);
        let title = name ? _('Rubric of %(name)s', { name }) : _('New rubric');
        if (kind === 'scale') {
          title = name ? _('Scale of %(name)s', { name }) : _('New scale');
        }
        showTitle(fieldset, title, uses);
        labelOptions(selects, ref, ownName || title);
      });
    });
  }

  // The weights of the criteria of each rubric sum 100; each scale tells its kind (data-kind),
  // continuous while its box is checked, and the value of each level is above the one of the
  // level before it, the first one 0 in a continuous scale
  update() {
    this.fieldsets('rubric').forEach((fieldset) => {
      showSum(fieldset.querySelector('tfoot .weight_total'), RubricFieldsets.rows(fieldset)
        .map((row) => row.querySelector('.weight input')));
    });
    this.fieldsets('scale').forEach((fieldset) => {
      const kind = fieldset.querySelector('.scale_kind input').checked ? 'continuous' : 'discrete';
      fieldset.dataset.kind = kind;
      const values = RubricFieldsets.rows(fieldset).map((row) => row.querySelector('.value input'));
      values.forEach((field, index) => {
        const lower = index > 0 ? numberOf(values[index - 1]) : Number.NaN;
        field.min = String(Number.isNaN(lower) ? 0 : Math.min(lower + VALUE_STEP, MAX_VALUE));
        field.max = String(index === 0 && kind === 'continuous' ? 0 : MAX_VALUE);
      });
    });
    this.selects('scale').forEach((select) => { select.dataset.previous = select.value; });
  }
}
