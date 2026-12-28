import RequisiteArrows from './requisite-arrows.js';

// Least credits that the width of a box has, so the name of a course without credits fits
const MIN_WIDTH = 1.5;

// The grid of the courses of a study plan (.plan_grid), a row per term with the boxes of its
// courses: as wide as their credits, in the color of the unit that teaches them, and with arrows
// from their requisites. The curriculum of the plan (curriculum.js) and the one of an offer of its
// courses (offered-sections.js) have it. The server answers another grid after each change, which
// needs setup() again
export default class CurriculumGrid {
  // The section of the page with the grid, HTMLElement
  section;

  // The arrows between the courses, RequisiteArrows
  arrows;

  constructor(section) {
    this.section = section;
    this.arrows = new RequisiteArrows(section);
  }

  // Prepares the grid that the section has now: the widths of the boxes, in the scale of the term
  // with the most credits, their colors, and the arrows between them
  setup() {
    const widthOf = (box) => Math.max(box.dataset.credits, MIN_WIDTH);
    this.section.querySelectorAll('.course')
      .forEach((box) => box.style.setProperty('--width', widthOf(box)));
    // The electives take several lines
    const totals = this.terms().map((term) => [...term.querySelectorAll('.course')]
      .reduce((sum, box) => sum + widthOf(box), 0));
    this.section.querySelector('.terms').style.setProperty('--total', Math.max(...totals, 1));
    this.colorUnits();
    this.arrows.setup();
  }

  // Returns the rows of the terms, HTMLElement[], without the one of the electives
  terms() {
    return [...this.section.querySelectorAll('.plan_term:not(.electives)')];
  }

  // Gives each unit that teaches courses a color of the palette of curriculum.css (data-color), in
  // the order of the server: the first one to the unit of the plan, and the next ones to the
  // others, in the order in which they entered the plan, so moving or adding courses does not
  // change them, nor does another emphasis. The units after the last color stay in gray
  colorUnits() {
    const units = this.section.querySelector('.plan_grid').dataset.units.split(' ');
    this.section.querySelectorAll('[data-unit]').forEach((element) => {
      element.dataset.color = units.indexOf(element.dataset.unit);
    });
  }
}
