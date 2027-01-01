import _ from '../i18n.js';
import SearchField from '../search-field.js';

// Fewest characters that find professors, the same as in src/units/head_search.py
const MIN_SEARCH_LENGTH = 2;

// Who coordinates a course of an offer, in its form (coordinator_form of
// offered_section_macros.html): a text field that finds the users with the role of professor, by
// their names or emails, the ones of the unit first, as {id, name, place}. A hidden field
// (coordinator_id) has the id of the chosen one, empty while the text is not a professor, which the
// server refuses. A box removes the coordinator that the course has, without choosing another one,
// and another one, only if the institution allows it, lets them see the grades of its sections,
// which is cleared for a new coordinator, so nobody takes the permission of the previous one
export default class CourseCoordinator extends SearchField {
  // The hidden field and the boxes, HTMLInputElement (the one of the grades, or undefined), and why
  // the text finds nobody, HTMLOutputElement
  field;

  remove;

  seesGrades;

  state;

  // The URL that finds the professors
  url;

  constructor(form) {
    const {
      coordinator, coordinator_id: field, remove_coordinator: remove, sees_grades: seesGrades,
    } = form.elements;
    super(coordinator, _('Professors found'), { minLength: MIN_SEARCH_LENGTH, key: 'users' });
    const container = coordinator.closest('.search_field');
    this.field = field;
    this.remove = remove;
    this.seesGrades = seesGrades;
    this.state = container.querySelector('output');
    this.url = container.dataset.url;
  }

  // The first letter that the user writes takes the place of the whole name. A course without
  // coordinator has nobody to remove
  start() {
    super.start();
    this.input.addEventListener('focus', () => this.input.select());
    this.remove.addEventListener('change', () => {
      this.cancel();
      this.input.disabled = this.remove.checked;
      if (this.seesGrades) {
        this.seesGrades.disabled = this.remove.checked;
      }
    });
    if (!this.field.value) {
      this.remove.closest('p').remove();
    }
  }

  // The text is not a professor until the user chooses them
  begin(text) {
    this.field.value = '';
    if (this.seesGrades) {
      this.seesGrades.checked = false;
    }
    this.state.textContent = '';
    return text !== '';
  }

  searchUrl(text) {
    return `${this.url}?${new URLSearchParams({ q: text })}`;
  }

  // Marks the first professor found, so Enter chooses them
  showItems(text, users, more) {
    if (!users.length) {
      this.state.textContent = _('No professor has this name or email. Add them first in the Professors tab of the unit.');
    } else if (more) {
      this.state.textContent = _('Write more letters to find other people.');
    }
    this.listItems(users);
    if (!this.list.hidden) {
      this.activate(0);
    }
  }

  fail() {
    this.state.textContent = _('The professors could not be searched. Try again later.');
  }

  static describe({ name, place }) {
    return [name, place];
  }

  choose({ id, name }) {
    this.cancel();
    this.field.value = id;
    this.input.value = name;
    this.state.textContent = '';
  }
}
