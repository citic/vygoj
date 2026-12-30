// The search above the tree of the units of an institution (institution.html), which filters its
// rows while the user types: a unit matches if it has every word of the search in its name, its
// acronym, its prefixes, or the name of its head, or if the word is its number of sections (only
// who manages units has these two). The units that contain it show too, in gray (data-context,
// admin.css), since the indentation tells nothing without them. The ones inside it do not:
// otherwise a search of the institution would show every unit
import {
  fold, keepWidth, searchWords, setupPageFilter,
} from '../filter.js';

class UnitFilter {
  constructor(tree) {
    // Container of the search and of the table, as wide as the table, HTMLElement
    this.tree = tree;
    // Search of the units, HTMLFormElement
    this.form = tree.querySelector('.list_search');
    // Table of the units, HTMLTableElement
    this.table = tree.querySelector('.data_table');
    // The units in the order of the tree, each one followed by the ones inside it, as
    // { row, level, text, sections }. The text leaves out the icons, whose names are text too
    this.units = [...this.table.querySelectorAll('.unit')].map((row) => ({
      row,
      level: Number(row.dataset.level),
      text: fold([...row.querySelectorAll('.full_name, .course_prefixes, .head')]
        .map((element) => element.textContent).join(' ')),
      sections: row.querySelector('.section_count')?.textContent.trim(),
    }));
    // Why there is no table, when nothing matches, HTMLElement
    this.empty = tree.querySelector('.empty');
  }

  start() {
    setupPageFilter(this.form, () => this.filter());
  }

  // Shows the units that match the search, and the ones that contain them; without a search, all
  filter() {
    const words = searchWords(this.form);
    keepWidth(this.tree, words.length > 0, () => this.showAll());
    // The last unit of each level, from the institution to the current unit
    const path = [];
    let found = false;
    this.units.forEach((unit) => {
      const matches = words.every((word) => unit.text.includes(word) || unit.sections === word);
      UnitFilter.show(unit, matches);
      path.splice(unit.level);
      if (matches) {
        found = true;
        path.filter(({ row }) => row.hidden)
          .forEach((parent) => UnitFilter.show(parent, true, true));
      }
      path.push(unit);
    });
    this.table.hidden = !found;
    this.empty.hidden = found;
    this.form.querySelector('.clear').hidden = this.form.querySelector('input').value === '';
  }

  // Shows or hides the row of the unit. isContext tells that it only shows where another one is
  static show({ row }, visible, isContext = false) {
    row.hidden = !visible;
    row.toggleAttribute('data-context', isContext);
  }

  // Shows the whole tree, whose width keepWidth() measures
  showAll() {
    this.table.hidden = false;
    this.units.forEach((unit) => UnitFilter.show(unit, true));
  }
}

new UnitFilter(document.querySelector('.unit_tree')).start();
