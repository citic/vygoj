import EditableTree from './editable-tree.js';

// The study plans of an academic unit with their offers of courses, one per term
// (offer_macros.html), as a table whose plans fold their offers. The page shows the courses of the
// chosen offer below
export default class Offers extends EditableTree {
  constructor(section) {
    super(section, '.offer_list');
  }

  // The link of the offer whose courses the page shows
  chosenLink() {
    const id = this.section.querySelector('.offered_courses')?.dataset.offer;
    return id ? this.section.querySelector(`#offer_${CSS.escape(id)} .name a`) : null;
  }

  // The title of the courses starts with the term of the offer
  showTitle(link) {
    this.section.querySelector('#offered_courses_title .term').textContent = link.textContent;
  }
}
