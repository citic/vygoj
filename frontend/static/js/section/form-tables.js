// Helpers of the tables of the form of the assessment schemes of a section
// (section_assessment.html): the components of the schemes (assessment.js), and the criteria of
// the rubrics and the levels of the scales (rubric-fieldsets.js), whose rows the professor adds
// and removes, so their fields are named again by their positions, and whose weights sum 100; and
// the titles of their fieldsets
import _ from '../i18n.js';

// Sum of the weights of the components of a scheme, and of the criteria of a rubric
export const TOTAL_WEIGHT = 100;
// Attributes that have the names of the fields, and the selector of the elements that have them
const NAMING_ATTRIBUTES = ['name', 'id', 'for', 'aria-describedby'];
export const NAMED = NAMING_ATTRIBUTES.map((name) => `[${name}]`).join(', ');

/**
 * Return the integer of the field, or 0 if it has none
 * @param {HTMLInputElement} field
 * @returns {number}
 */
export function integerOf(field) {
  return Number.parseInt(field?.value, 10) || 0;
}

/**
 * Show the sum of the weights of the fields of the output, and make the last one invalid while
 * it is not TOTAL_WEIGHT, so the form cannot be sent; each field keeps its own error first (by
 * position), and the others are valid, also the one that was the last one before a row was added
 * after it
 * @param {HTMLOutputElement} output
 * @param {HTMLInputElement[]} fields
 * @param {string[]} errors
 */
export function showSum(output, fields, errors = []) {
  const total = fields.reduce((sum, field) => sum + integerOf(field), 0);
  const valid = total === TOTAL_WEIGHT;
  output.value = String(total);
  output.dataset.status = valid ? 'valid' : 'invalid';
  fields.forEach((field, index) => {
    const sumError = valid || index < fields.length - 1 ? '' : output.dataset.error;
    field.setCustomValidity(errors[index] || sumError);
  });
}

/**
 * Replace the prefix of the naming attributes of the elements
 * @param {Element[]} elements
 * @param {RegExp} pattern
 * @param {string} prefix
 */
export function rename(elements, pattern, prefix) {
  elements.forEach((element) => {
    NAMING_ATTRIBUTES.filter((name) => element.hasAttribute(name)).forEach((name) => {
      element.setAttribute(name, element.getAttribute(name).replace(pattern, prefix));
    });
  });
}

/**
 * Return the copy of the first element of the template, with its buttons shown
 * @param {HTMLTemplateElement} template
 * @returns {Element}
 */
export function copyOf(template) {
  const copy = template.content.firstElementChild.cloneNode(true);
  copy.querySelectorAll('button').forEach((button) => { button.hidden = false; });
  return copy;
}

/**
 * Return whether the professor may change the control: it is in the page, in a fieldset that is
 * not read only, and enabled
 * @param {HTMLSelectElement} control
 * @returns {boolean}
 */
export function editable(control) {
  const fieldset = control.closest('fieldset');
  return Boolean(fieldset) && !fieldset.disabled && !control.disabled;
}

/**
 * Return the name of a scheme, rubric, or scale for its title: its own, or, while it has none, the
 * name of the first row that uses it and how many more do, so the title is short however many use
 * it, or an empty text (fieldset_title() of rubric_form.py)
 * @param {string} name
 * @param {string[]} uses
 * @returns {string}
 */
export function titleName(name, uses) {
  return name || (uses.length > 1 ? `${uses[0]} +${uses.length - 1}` : uses[0] ?? '');
}

/**
 * Show the title of the fieldset in its legend, whose own title tells the rows that use it
 * @param {HTMLFieldSetElement} fieldset
 * @param {string} title
 * @param {string[]} uses
 */
export function showTitle(fieldset, title, uses = []) {
  const toggle = fieldset.querySelector('legend .toggle');
  toggle.querySelector('.title').textContent = title;
  toggle.title = uses.length ? _('Used by: %(names)s', { names: uses.join(', ') }) : '';
}

/**
 * Add an option of the value to the selects, before their option of the given value (the one that
 * creates a new item); the ones without that option, e.g. the breakdown of the concepts, which
 * takes only rubrics, do not get it
 * @param {HTMLSelectElement[]} selects
 * @param {string} value
 * @param {string} before
 * @returns {HTMLOptionElement[]} the options
 */
export function addOptions(selects, value, before) {
  return selects.map((select) => select.querySelector(`option[value="${before}"]`))
    .filter(Boolean)
    .map((create) => {
      const option = document.createElement('option');
      option.value = value;
      create.before(option);
      return option;
    });
}

/**
 * Label the options of the value of the selects
 * @param {HTMLSelectElement[]} selects
 * @param {string} value
 * @param {string} label
 */
export function labelOptions(selects, value, label) {
  selects.forEach((select) => {
    const option = select.querySelector(`option[value="${CSS.escape(value)}"]`);
    if (option) {
      option.textContent = label;
    }
  });
}
