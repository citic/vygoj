// The values of continuous scales in the grades of tasks (#229, task_macros.html, task-grades.js):
// the professor chooses the level of a criterion or of a task from a list, whose options have the
// minimum of their levels in order, and types the value in the field after it, enabled while a
// level is chosen, with the range of the level as its placeholder: from its minimum up to the
// minimum of the next level, excluded ([72.5, 82.5[), or up to 100 for the last level
// ([92.5, 100]). The field is invalid while its value is out of that range (setCustomValidity()),
// so it is not saved until the professor corrects it or chooses its level
import _ from '../i18n.js';

// The value of the top of a continuous scale (MAX_VALUE of src/courses/rubric.py)
const MAX_VALUE = 100;

// Returns the range of the level chosen in the list (select): its minimum and its end, the
// minimum of the next level or MAX_VALUE for the last one (last), included only by the last one,
// as numbers and as texts, or null while no level is chosen
function levelRange(select) {
  const option = select.selectedOptions[0];
  if (!option?.value) {
    return null;
  }
  const next = option.nextElementSibling;
  const end = next?.value ?? String(MAX_VALUE);
  return {
    min: Number(option.value), end: Number(end), last: !next, text: `[${option.value}, ${end}${next ? '[' : ']'}`,
  };
}

// Returns whether the value (a number) is in the range of a level (levelRange())
function inRange(value, { min, end, last }) {
  return value >= min && (last ? value <= end : value < end);
}

// Marks the field of the value invalid while its value is out of the range of the level chosen in
// the list before it (select), with a message that tells the range
export function checkValue(select, field) {
  const range = levelRange(select);
  const outside = range && field.value !== '' && !inRange(field.valueAsNumber, range);
  field.setCustomValidity(outside ? _('Type a value in %(range)s, or choose its level.', { range: range.text }) : '');
}

// Shows the field of the value for the level chosen in the list before it (select): enabled with
// the range of the level as its placeholder, or disabled and empty while no level is chosen
export function showRange(select, field) {
  const range = levelRange(select);
  field.disabled = !range;
  field.placeholder = range?.text ?? '';
  if (!range) {
    field.value = '';
  }
  checkValue(select, field);
}

// Returns the list of the levels of the field of a value of a continuous scale (field), the
// select of its cell for a criterion, or of the cell before it for a task, or null for another
// field
export function levelsOf(field) {
  if (field.tagName !== 'INPUT') {
    return null;
  }
  if (field.name === 'criterion') {
    return field.closest('td').querySelector('select[name="criterion_level"]');
  }
  return field.name === 'scale_value'
    ? field.closest('tr').querySelector('select[name="scale_level"]') : null;
}

// Returns the field of the value of the list of levels of a continuous scale (select), or null
// for another list
export function valueOf(select) {
  if (select.name === 'criterion_level') {
    return select.closest('td').querySelector('input[name="criterion"]');
  }
  return select.name === 'scale_level'
    ? select.closest('tr').querySelector('input[name="scale_value"]') : null;
}
