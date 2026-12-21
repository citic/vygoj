// Form of the assessment scheme of a section (section_assessment.html), in the Assessment tab of
// the settings of its page: the (+) of a row adds a component of tasks below it, copied from the
// template of the table, and the (−) of a component of tasks removes it, up to the maximum of
// components (data-max-components); the fields of the rows are named by their position
// (components-N-weight), so they follow the order of the table. The total row sums the tasks and
// the weights, which are invalid while they do not sum 100, a component counts at most its
// tasks, and one without tasks weighs nothing. The scale of the concepts hides while they weigh
// nothing, and its fields are disabled then, so the server keeps it as it is; its weights sum 100
// too, and the points of each level never go below the ones of the level before it. Apply is
// enabled while the form is valid and changed. The server checks every field again

// Sum of the weights of the components, and of the dimensions of the concepts
const TOTAL_WEIGHT = 100;
// Fields of the points of the levels of the assessments of concepts, from the lowest
const LEVEL_FIELDS = ['level0_points', 'level1_points', 'level2_points', 'level3_points'];
// The position of a row in the names and ids of its fields
const POSITION = /^components-(\d+|__index__)-/;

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

class AssessmentFormManager {
  // The form of the scheme, HTMLFormElement
  form;

  // The rows of the components, HTMLTableSectionElement
  body;

  // The row of a new component of tasks, HTMLTemplateElement
  template;

  // The sums of the tasks and of the weights of the total row, HTMLOutputElement
  taskTotal;

  weightTotal;

  // The scale of the concepts, if the course has concepts, HTMLFieldSetElement
  scale;

  // Apply, HTMLButtonElement
  applyButton;

  // Most components of a scheme, number
  maxComponents;

  // The values of the form when the page loaded, string
  initialValues;

  constructor(form) {
    this.form = form;
    this.body = form.querySelector('.components_table > tbody');
    this.template = form.querySelector('#component_template');
    this.taskTotal = form.querySelector('#task_total');
    this.weightTotal = form.querySelector('#weight_total');
    this.scale = form.querySelector('.concept_scale');
    this.applyButton = form.querySelector('input[type="submit"], button[type="submit"]');
    this.maxComponents = Number.parseInt(form.dataset.maxComponents, 10);
    this.form.querySelectorAll('.components_table button').forEach((button) => {
      button.hidden = false;
    });
    this.body.addEventListener('click', (event) => this.clicked(event));
    this.form.addEventListener('input', () => this.update());
    this.renumber();
    this.update();
    this.initialValues = this.values();
    this.updateApplyButton();
  }

  // The values of the form, as a text that tells whether they changed
  values() {
    return new URLSearchParams(new FormData(this.form)).toString();
  }

  // The rows of the components, in their order, HTMLTableRowElement[]
  rows() {
    return [...this.body.rows];
  }

  // The (+) of a row adds a component of tasks below it, with its name focused, and the (−) of
  // a component of tasks removes it, focusing the row that takes its place
  clicked({ target }) {
    const button = target.closest('button');
    const row = button?.closest('tr');
    if (button?.classList.contains('add') && this.rows().length < this.maxComponents) {
      const added = this.template.content.firstElementChild.cloneNode(true);
      added.querySelectorAll('button').forEach((element) => { element.hidden = false; });
      row.after(added);
      this.renumber();
      added.querySelector('.name input').focus();
    } else if (button?.classList.contains('remove')) {
      const next = row.nextElementSibling ?? row.previousElementSibling;
      row.remove();
      this.renumber();
      next.querySelector('button.remove, button.add')?.focus();
    } else {
      return;
    }
    this.update();
  }

  // Number the rows and name their fields by their positions, so the server reads them in the
  // order of the table
  renumber() {
    this.rows().forEach((row, index) => {
      row.querySelector('.position').textContent = String(index + 1);
      row.querySelectorAll('[name], [id]').forEach((element) => {
        ['name', 'id'].filter((name) => element.hasAttribute(name)).forEach((name) => {
          element.setAttribute(name, element.getAttribute(name)
            .replace(POSITION, `components-${index}-`));
        });
      });
    });
    const full = this.rows().length >= this.maxComponents;
    this.body.querySelectorAll('button.add').forEach((button) => { button.disabled = full; });
  }

  // The totals, the rules between the fields, the scale of the concepts, and Apply follow the
  // fields
  update() {
    const rows = this.rows();
    let tasks = 0;
    rows.forEach((row) => {
      const count = row.querySelector('.task_count input');
      const counted = row.querySelector('.counted input');
      const weight = row.querySelector('.weight input');
      const known = count ? count.value !== '' : 'count' in row.dataset;
      const number = count ? integerOf(count) : Number.parseInt(row.dataset.count, 10) || 0;
      tasks += number;
      if (counted) {
        counted.max = String(Math.max(number, 1));
      }
      const empty = known && number === 0 && integerOf(weight) > 0;
      weight.setCustomValidity(empty ? this.weightTotal.dataset.emptyError : '');
    });
    this.taskTotal.value = String(tasks);
    showSum(this.weightTotal, rows.map((row) => row.querySelector('.weight input')));
    this.updateScale(rows.find((row) => row.dataset.kind === 'concepts'));
    this.updateApplyButton();
  }

  // The scale of the concepts shows while they weigh, or their weight is not a number yet. Its
  // weights sum 100, and each level has at least the points of the level before it, and the top
  // one more than 0
  updateScale(conceptsRow) {
    if (!this.scale) {
      return;
    }
    const weight = conceptsRow.querySelector('.weight input').value;
    this.scale.hidden = weight !== '' && Number.parseInt(weight, 10) === 0;
    this.scale.disabled = this.scale.hidden;
    const output = this.scale.querySelector('.weight_sum output');
    showSum(output, output.htmlFor.value.split(' ').map((id) => document.getElementById(id)));
    const levels = LEVEL_FIELDS.map((name) => this.form.elements[name]);
    levels.slice(1).forEach((field, index) => {
      const lower = integerOf(levels[index]);
      field.min = String(field === levels.at(-1) ? Math.max(lower, 1) : lower);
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

const form = document.querySelector('#assessment_form');
if (form) {
  // eslint-disable-next-line no-new -- the manager lives in the listeners of the form
  new AssessmentFormManager(form);
}
