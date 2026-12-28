import EditableTree from './editable-tree.js';
import SectionProfessors from './section-professors.js';

// The courses of the chosen offer of an academic unit with their sections (offer_macros.html), as a
// table whose courses fold their sections, below the table of the offers (offers.js)
export default class OfferedSections extends EditableTree {
  constructor(section) {
    super(section, '.section_list');
  }

  // The form finds the professors of the section, and starts with the ones that it has
  // eslint-disable-next-line class-methods-use-this -- EditableTree calls it
  prepareForm(form, { dataset }) {
    new SectionProfessors(form.querySelector('.professors_field'), JSON.parse(dataset.professors ?? '[]')).start();
  }
}
