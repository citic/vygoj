// The columns of a table that the user hides and shows with the menu of the form above it
// (column_menu of macros.html), and resizes with the separators of their headers
// (column-resizer.js): the contents of a course (course/contents-table.js) and the concepts of a
// section (section/progress-table.js). A column is the class of its cells. The table tells the ones
// that the user chose in data-hidden-columns and data-shown-columns, separated by spaces, for the
// rules of courses.css, which also hide some columns that the user has not chosen in narrow pages.
// The choices and the widths are kept in localStorage
import { columnResizer, setupResizers, tellWidth } from './column-resizer.js';

export default class TableColumns {
  // The table, HTMLTableElement, and its menu, HTMLElement
  table;

  menu;

  // Key of localStorage of the choices and the widths, string
  key;

  // Columns that the user resizes, as { name: { label, property, edge, min, max(), width() } }: the
  // label of its separator, the custom property of the table that sets its width, the edge of the
  // header where its separator is, its bounds in pixels, and the width that it takes until the user
  // sets one, Object
  resizable;

  // Whether the user chose to show or to hide each column, { name: boolean }, and the widths in
  // pixels that they set, { name: number }, without the columns that they have not changed
  shown = {};

  widths = {};

  constructor(table, menu, key, resizable = {}) {
    this.table = table;
    this.menu = menu;
    this.key = key;
    this.resizable = resizable;
    this.load();
    this.showColumns();
    this.setupMenu();
    this.addSeparators();
    if (Object.keys(resizable).length > 0) {
      setupResizers(table, {
        width: (column) => this.width(column),
        resize: (column, width) => this.resize(column, width),
        save: () => this.save(),
      });
    }
  }

  // The names of the columns of the menu
  get names() {
    return [...this.menu.querySelectorAll('input')].map((input) => input.value);
  }

  // Reads the choices and the widths, checked: localStorage is not trusted
  load() {
    let saved = null;
    try {
      saved = JSON.parse(window.localStorage.getItem(this.key));
    } catch {
      saved = null;
    }
    this.names.forEach((name) => {
      if (typeof saved?.shown?.[name] === 'boolean') {
        this.shown[name] = saved.shown[name];
      }
    });
    Object.keys(this.resizable).forEach((name) => {
      const width = saved?.widths?.[name];
      if (Number.isFinite(width) && width >= 0) {
        this.widths[name] = width;
      }
    });
  }

  // Keeps the choices and the widths
  save() {
    const { shown, widths } = this;
    window.localStorage.setItem(this.key, JSON.stringify({ shown, widths }));
  }

  // Tells the rules of the table the columns that the user chose to hide and to show
  showColumns() {
    const chosen = (value) => this.names.filter((name) => this.shown[name] === value).join(' ');
    this.table.dataset.hiddenColumns = chosen(false);
    this.table.dataset.shownColumns = chosen(true);
  }

  // The menu shows its boxes while it is open (aria-expanded of its button), checked for the
  // columns that the table shows now, also when the width of the page changes. A box hides or
  // shows its column at once, and Escape, a press out of the menu, or the focus leaving it close
  // it. Its boxes are not part of the search of its form
  setupMenu() {
    const button = this.menu.querySelector('button');
    const list = this.menu.querySelector('.columns');
    const open = (isOpen) => {
      button.ariaExpanded = String(isOpen);
      list.hidden = !isOpen;
    };
    const check = () => this.menu.querySelectorAll('input').forEach((input) => {
      input.checked = this.isShown(input.value);
    });
    button.addEventListener('click', () => {
      check();
      open(list.hidden);
    });
    new ResizeObserver(() => list.hidden || check()).observe(this.table);
    this.menu.addEventListener('input', (event) => event.stopPropagation());
    this.menu.addEventListener('change', ({ target }) => {
      this.shown[target.value] = target.checked;
      this.showColumns();
      this.save();
    });
    this.menu.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !list.hidden) {
        event.preventDefault();
        open(false);
        button.focus();
      } else if (event.key === 'Enter' && event.target !== button) {
        // Enter in a box would send the form of the search
        event.preventDefault();
      }
    });
    this.menu.addEventListener('focusout', ({ relatedTarget }) => {
      if (relatedTarget && !this.menu.contains(relatedTarget)) {
        open(false);
      }
    });
    document.addEventListener('pointerdown', ({ target }) => {
      if (!this.menu.contains(target)) {
        open(false);
      }
    });
    this.menu.hidden = false;
  }

  // Whether the table shows the column now, by the choice of the user or by the width of the page
  isShown(name) {
    const cell = this.table.querySelector(`.${CSS.escape(name)}`);
    return cell !== null && window.getComputedStyle(cell).display !== 'none';
  }

  // Adds the separators to the headers of the columns that the user resizes, and applies their
  // widths. A table that makes its headers again calls it again
  addSeparators() {
    Object.entries(this.resizable).forEach(([name, { label, edge }]) => {
      this.table.querySelector(`thead .${CSS.escape(name)}`)
        ?.append(columnResizer(name, label, { edge }));
      this.applyWidth(name);
    });
  }

  // The width of the column in pixels: the one that the user set, within the bounds of the page
  // now, or else the one that it takes
  width(name) {
    const { max, width } = this.resizable[name];
    return Math.min(this.widths[name] ?? width(), max());
  }

  // Sets the width of the column in pixels, within its bounds
  resize(name, width) {
    const { min, max } = this.resizable[name];
    this.widths[name] = Math.round(Math.max(Math.min(width, max()), min));
    this.applyWidth(name);
  }

  // Applies the width of the column that the user set, if any, and tells its separator
  applyWidth(name) {
    const { property, min, max } = this.resizable[name];
    if (this.widths[name] !== undefined) {
      this.table.style.setProperty(property, `${this.widths[name]}px`);
    }
    tellWidth(this.table, name, { min, max: max(), width: this.width(name) });
  }
}
