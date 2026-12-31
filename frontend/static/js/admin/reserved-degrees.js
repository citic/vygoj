import _ from '../i18n.js';
import ChosenField from '../chosen-field.js';

// Fewest characters that find degrees, the same as in src/units/head_search.py
const MIN_SEARCH_LENGTH = 2;

// The degrees that a section of an academic unit is reserved for, in its form (offered_section_form
// of offered_section_macros.html), up to data-max: a text field that finds the ones that have the
// course of the section in their study plan, by their names or codes, as {id, name, place}, and the
// chosen ones below it, each one with a button that takes its reservation away
export default class ReservedDegrees extends ChosenField {
  // The id of the course of the section, string
  course;

  constructor(container, course, degrees) {
    super(container, _('Degrees found'), {
      minLength: MIN_SEARCH_LENGTH,
      key: 'degrees',
      field: 'degree_ids',
      icon: 'delete',
      texts: {
        choose: _('Choose a degree in the list, or empty the text'),
        none: _('No degree with the course in its study plan has this name or code.'),
        repeated: _('The degree is already in the list.'),
        more: _('Write more letters to find other degrees.'),
        failed: _('The degrees could not be searched. Try again later.'),
        full: _('A section is reserved for at most %(max)s degrees.', { max: container.dataset.max }),
      },
    });
    this.course = course;
    this.chosenItems = degrees;
  }

  start() {
    super.start();
    this.show();
  }

  searchUrl(text) {
    return `${this.container.dataset.url}?${new URLSearchParams({ course: this.course, q: text })}`;
  }
}
