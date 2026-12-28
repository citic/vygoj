import FloatingForm from '../floating-form.js';
import TreeTable from '../tree-table.js';

// A tab of the page of an academic unit with a table whose rows fold the ones inside them
// (TreeTable): its degrees with their study plans (degrees.js), these ones with their offers
// (offers.js), and the courses of an offer with their sections (offered-sections.js), which extend
// it. The buttons of the rows, and the one that adds the first level, open forms over them, and the
// server answers the table again after a change. The buttons that change something at once ask
// first, as the other forms with data-confirm (confirm.js)
export default class EditableTree {
  // The section of the tab, HTMLElement, and the selector of the element that the server answers,
  // with the table, string
  section;

  list;

  // The form that is open, FloatingForm
  form;

  // The table, TreeTable, or null while it has no rows
  tree = null;

  constructor(section, list) {
    this.section = section;
    this.list = list;
    this.form = new FloatingForm(
      section.dataset.csrfToken,
      (html, button) => this.replace(html, button),
      (form) => this.prepareForm(form, this.form.button),
    );
  }

  start() {
    this.section.addEventListener('click', (event) => {
      // What the page shows of the chosen row, in the same section, has its own buttons
      if (!event.target.closest(this.list)) {
        return;
      }
      const button = event.target.closest('.open_form');
      const title = TreeTable.titleOf(event);
      if (button) {
        this.form.open(button);
      } else if (title) {
        this.tree.toggle(title);
      } else if (event.target.closest('thead th.name button')) {
        this.tree.toggleAll();
      }
    });
    this.setup();
  }

  // Prepares the table: folds the rows that the user had folded, and shows the buttons, which
  // without scripts do nothing, or change something without asking
  setup() {
    const list = this.section.querySelector(this.list);
    const table = list.querySelector('.tree_table');
    this.tree = null;
    if (table) {
      this.tree = new TreeTable(table, `${list.dataset.key}/collapsed`);
      this.tree.restore();
    }
    list.querySelectorAll('.open_form, form[data-confirm] button')
      .forEach((button) => { button.hidden = false; });
    const link = this.chosenLink();
    if (link) {
      link.setAttribute('aria-current', 'true');
      this.showTitle(link);
    }
  }

  // What each table does --------------------------------------------------------------------------

  // The link of the row that the page shows below the table, HTMLElement, or null without any
  // eslint-disable-next-line class-methods-use-this -- the tables with links have their own
  chosenLink() {
    return null;
  }

  // Gives what the page shows of the chosen row the name that its link has after a change
  // showTitle(link)

  // Prepares the form (HTMLFormElement) that the button (HTMLButtonElement) opened
  // eslint-disable-next-line class-methods-use-this -- the tables with such forms have their own
  prepareForm() {}

  // Changes ---------------------------------------------------------------------------------------

  // The ids of the rows of the table, string[]
  rowIds() {
    return [...this.section.querySelectorAll(`${this.list} tbody tr`)].map((row) => row.id);
  }

  // Puts the table that the server answered to the form of the button in the place of the current
  // one, and gives the focus to the row that it adds, or else to the one that changed
  replace(html, { dataset: { url } }) {
    const ids = this.rowIds();
    // The parser runs no scripts, and the server wrote the fragment with a template
    const list = new DOMParser().parseFromString(html, 'text/html').querySelector(this.list);
    this.section.querySelector(this.list).replaceWith(document.adoptNode(list));
    this.setup();
    const added = document.getElementById(this.rowIds().find((id) => !ids.includes(id)));
    if (added) {
      this.tree.reveal(added);
    }
    const button = added?.querySelector('.open_form[data-values]')
      ?? (url && this.section.querySelector(`.open_form[data-url="${CSS.escape(url)}"]`));
    button?.focus();
  }
}
