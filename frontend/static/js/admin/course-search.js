import _ from '../i18n.js';
import SearchField from '../search-field.js';

// Fewest characters that find courses
const MIN_SEARCH_LENGTH = 2;

// The code of a course in the form of a study plan: while the user writes a code or a name, a list
// shows the courses of the institution that have it, found by the server (url), and choosing one
// fills the form with its name and unit, and with the credits of the last plan that got it. A code
// that is not in the list is a new course, whose unit comes from its first letters (unit)
export default class CourseSearch extends SearchField {
  url;

  // The field of the academic unit that teaches the course, TeachingUnit
  unit;

  constructor(input, url, unit) {
    super(input, _('Courses found'), { minLength: MIN_SEARCH_LENGTH, key: 'courses' });
    this.url = url;
    this.unit = unit;
  }

  // Any code is valid
  begin(text) {
    this.unit.infer(text);
    return true;
  }

  searchUrl(text) {
    return `${this.url}?${new URLSearchParams({ q: text })}`;
  }

  // Shows the courses that have the text. A whole code fills the form while it has no name
  showItems(text, courses) {
    const exact = courses.find(({ code }) => code.toLowerCase() === text.toLowerCase());
    const { name } = this.input.form?.elements ?? {};
    if (exact && name && !name.value) {
      this.fill(exact);
    }
    this.listItems(courses, courses.length > (exact ? 1 : 0));
  }

  // The user may write a course without the list
  // eslint-disable-next-line class-methods-use-this -- as begin()
  fail() {}

  static describe({ code, name }) {
    return [code, name];
  }

  choose(course) {
    this.input.value = course.code;
    this.fill(course);
    this.showList(false);
  }

  fill({
    name, credits, unit, unit_id: id,
  }) {
    const { elements } = this.input.form;
    elements.name.value = name;
    // A course that only has sections, without a plan, has no credits
    elements.credits.value = credits ?? '';
    this.unit.take({ id, name: unit });
  }
}
