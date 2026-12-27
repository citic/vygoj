// The rows of a table that are a tree (tree-table.css): each one has its level (data-level), and is
// followed by the ones inside it. The name of the rows that contain others (th.name) has a button
// that folds them, and the button of the header of the table folds them all. The titles of the
// folded rows are kept in localStorage. The contents of a course (course/contents-table.js) and the
// degrees of an academic unit (admin/degrees.js) use it

// The buttons of the titles, which fold their rows
const TITLES = 'tbody th.name button[aria-expanded]';

export default class TreeTable {
  // The table, HTMLTableElement
  table;

  // The key of localStorage with the titles of the folded rows, one per line, string
  key;

  constructor(table, key) {
    this.table = table;
    this.key = key;
    // Rows have the depth of their level. The deepest ones share it, as their titles stay <h6>
    const rows = [...table.querySelectorAll('tbody tr')];
    this.top = Math.min(...rows.map((row) => Number(row.dataset.level)));
    rows.forEach((row) => {
      row.style.setProperty('--depth', Math.min(row.dataset.level - this.top, 3));
    });
  }

  // The buttons of the titles, HTMLButtonElement[], only the ones of the first level if asked to
  buttons(first = false) {
    return [...this.table.querySelectorAll(TITLES)].filter((button) => !first
      || Number(button.closest('tr').dataset.level) === this.top);
  }

  // The button of the title of an event, HTMLButtonElement, or null for other elements
  static titleOf({ target }) {
    return target.closest(TITLES);
  }

  // Whether the rows of the title of the button are shown
  static isExpanded(button) {
    return button.getAttribute('aria-expanded') === 'true';
  }

  // Shows or hides every row inside the one of the button
  static expand(button, expanded) {
    const header = button.closest('tr');
    const level = Number(header.dataset.level);
    button.setAttribute('aria-expanded', expanded);
    for (let row = header.nextElementSibling; row && Number(row.dataset.level) > level;
      row = row.nextElementSibling) {
      row.hidden = !expanded;
      row.querySelector(':scope > th.name button')?.setAttribute('aria-expanded', expanded);
    }
  }

  // Shows or hides the rows of the title of the button, and remembers it
  toggle(button) {
    TreeTable.expand(button, !TreeTable.isExpanded(button));
    this.save();
  }

  // Whether the button of the header would expand the rows: it folds them while one of the first
  // level at least is expanded
  expandsAll() {
    return !this.buttons(true).some(TreeTable.isExpanded);
  }

  // Folds or expands all the rows
  toggleAll() {
    const expanded = this.expandsAll();
    this.buttons(true).forEach((button) => TreeTable.expand(button, expanded));
    this.save();
  }

  // Shows the row, expanding the ones that contain it. Expanding the outermost folded one shows
  // every row inside it
  reveal(row) {
    let level = Number(row.dataset.level);
    let folded = null;
    for (let header = row.previousElementSibling; header && level > this.top;
      header = header.previousElementSibling) {
      if (Number(header.dataset.level) < level) {
        level = Number(header.dataset.level);
        const button = header.querySelector(':scope > th.name button');
        if (!TreeTable.isExpanded(button)) {
          folded = button;
        }
      }
    }
    if (folded) {
      TreeTable.expand(folded, true);
      this.save();
    }
  }

  // The button of the header shows its arrow expanded while any row is expanded
  showToggleAll() {
    this.table.querySelector('thead th.name button')
      ?.setAttribute('aria-expanded', this.buttons().some(TreeTable.isExpanded));
  }

  // Remembers the folded rows
  save() {
    const folded = this.buttons().filter((button) => !TreeTable.isExpanded(button));
    window.localStorage.setItem(this.key, folded.map((button) => button.textContent).join('\n'));
    this.showToggleAll();
  }

  // Folds the rows that the user had folded
  restore() {
    const titles = (window.localStorage.getItem(this.key) ?? '').split('\n');
    this.buttons().filter((button) => titles.includes(button.textContent))
      .forEach((button) => TreeTable.expand(button, false));
    this.save();
  }
}
