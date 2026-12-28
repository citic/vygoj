import _ from '../i18n.js';
import ChosenField from '../chosen-field.js';

// Fewest characters that find professors, the same as in src/units/head_search.py
const MIN_SEARCH_LENGTH = 2;

// The professors of a section that an academic unit offers, in its form (offered_section_form of
// offered_section_macros.html), up to data-max: a text field that finds the users with the role of
// professor, by their names or emails, the ones of the unit first, as {id, name, place}
export default class SectionProfessors extends ChosenField {
  constructor(container, professors) {
    super(container, _('Professors found'), {
      minLength: MIN_SEARCH_LENGTH,
      key: 'users',
      field: 'professor_ids',
      texts: {
        choose: _('Choose a professor in the list, or empty the text'),
        none: _('No professor has this name or email. Add them first in the Professors tab of the unit.'),
        repeated: _('The professor is already in the list.'),
        more: _('Write more letters to find other people.'),
        failed: _('The professors could not be searched. Try again later.'),
        full: _('A section has at most %(max)s professors.', { max: container.dataset.max }),
      },
    });
    this.chosenItems = professors;
  }

  start() {
    super.start();
    this.show();
  }

  searchUrl(text) {
    return `${this.container.dataset.url}?${new URLSearchParams({ q: text })}`;
  }
}
