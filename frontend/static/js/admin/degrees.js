import FloatingForm from '../floating-form.js';
import TreeTable from '../tree-table.js';

// The degrees of an academic unit with their study plans (degree_macros.html), as a table
// whose degrees fold their plans. The buttons of the rows, and the one that adds a degree, open
// the forms of a degree or of a plan over them, and the server answers the table again after a
// change. The buttons that delete ask first, as every form of these pages (admin.js)
export default class Degrees {
  // The section of the page with the degrees, HTMLElement
  section;

  // The form that is open, FloatingForm
  form;

  // The table, TreeTable, or null while the unit has no degrees
  tree = null;

  constructor(section) {
    this.section = section;
    this.form = new FloatingForm(
      section.dataset.csrfToken,
      (html, { dataset }) => this.replace(html, dataset.url),
    );
  }

  start() {
    this.section.addEventListener('click', (event) => {
      // The curriculum of a plan, in the same section, has its own buttons (curriculum.js)
      if (!event.target.closest('.degree_list')) {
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

  // Prepares the table: folds the degrees that the user had folded, and shows the buttons, which
  // without the scripts of the page do nothing, or delete without asking
  setup() {
    const table = this.section.querySelector('.tree_table');
    this.tree = null;
    if (table) {
      const { key } = this.section.querySelector('.degree_list').dataset;
      this.tree = new TreeTable(table, `${key}/collapsed`);
      this.tree.restore();
    }
    this.section.querySelectorAll('.degree_list :is(.open_form, .delete_form button)')
      .forEach((button) => { button.hidden = false; });
    this.markPlan();
  }

  // Marks the study plan whose curriculum the page shows, which takes the name of its row
  markPlan() {
    const id = this.section.querySelector('.plan_grid')?.dataset.plan;
    const link = id && this.section.querySelector(`#plan_${CSS.escape(id)} .name a`);
    if (link) {
      link.setAttribute('aria-current', 'true');
      document.getElementById('curriculum_title').textContent = link.textContent;
    }
  }

  // The ids of the rows of the table, string[]
  rowIds() {
    return [...this.section.querySelectorAll('tbody tr')].map((row) => row.id);
  }

  // Puts the table that the server answered to the form of the URL in the place of the current one,
  // and gives the focus to the row that it adds, or else to the one that changed
  replace(html, url) {
    const ids = this.rowIds();
    // The parser runs no scripts, and the server wrote the fragment with a template
    const list = new DOMParser().parseFromString(html, 'text/html').querySelector('.degree_list');
    this.section.querySelector('.degree_list').replaceWith(document.adoptNode(list));
    this.setup();
    const added = document.getElementById(this.rowIds().find((id) => !ids.includes(id)));
    if (added) {
      this.tree.reveal(added);
    }
    const button = added?.querySelector('.open_form[data-values]')
      ?? this.section.querySelector(`.open_form[data-url="${CSS.escape(url)}"]`);
    button?.focus();
  }
}
