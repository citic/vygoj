import EditableTree from './editable-tree.js';

// The degrees of an academic unit with their study plans (degree_macros.html), as a table whose
// degrees fold their plans. The page shows the curriculum of the chosen plan below (curriculum.js)
export default class Degrees extends EditableTree {
  constructor(section) {
    super(section, '.degree_list');
  }

  // The link of the study plan whose curriculum the page shows
  chosenLink() {
    const id = this.section.querySelector('.plan_grid')?.dataset.plan;
    return id ? this.section.querySelector(`#plan_${CSS.escape(id)} .name a`) : null;
  }

  // The title of the curriculum is the name of the plan
  // eslint-disable-next-line class-methods-use-this -- EditableTree calls it
  showTitle(link) {
    document.getElementById('curriculum_title').textContent = link.textContent;
  }
}
