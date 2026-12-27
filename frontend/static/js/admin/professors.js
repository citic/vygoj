import _ from '../i18n.js';
import FloatingForm from '../floating-form.js';
import ProfessorFilter from './professor-filter.js';
import ProfessorSearch from './professor-search.js';

// The professors of an academic unit, the current and the former ones (professor_macros.html). The
// buttons of the rows, and the one that adds a professor, open their form over the tables, and the
// server answers both again after a change. The buttons that remove ask first, as the other forms
// with data-confirm (confirm.js)
export default class Professors {
  // The section of the page with the professors, HTMLElement
  section;

  // The form that is open, FloatingForm
  form;

  // The search above the tables, ProfessorFilter, or null without professors
  filter = null;

  constructor(section) {
    this.section = section;
    this.form = new FloatingForm(
      section.dataset.csrfToken,
      (html, { dataset }) => this.replace(html, dataset.url),
      (form) => this.prepare(form),
    );
  }

  start() {
    this.section.addEventListener('click', (event) => {
      const button = event.target.closest('.open_form');
      if (button) {
        this.form.open(button);
      }
    });
    this.setup();
  }

  // Shows the buttons and the search, which without scripts do nothing, or remove without asking.
  // The search has the given text, or else the one that the browser kept
  setup(text) {
    this.section.querySelectorAll(':is(.open_form, .delete_form button)')
      .forEach((button) => { button.hidden = false; });
    const list = this.section.querySelector('.professor_list');
    this.filter = list.querySelector('.list_search') ? new ProfessorFilter(list) : null;
    this.filter?.start(text);
  }

  // Prepares the form of a new professor, who is found while the user writes, or the one of a row,
  // which has their name (data-name) and tells their base unit (data-base)
  prepare(form) {
    const { name, base } = this.form.button.dataset;
    const search = form.querySelector('.head_search');
    if (base) {
      const title = document.createElement('p');
      title.className = 'user';
      title.textContent = name;
      search.replaceWith(title);
      Professors.showBase(form, JSON.parse(base));
    } else {
      Professors.showBase(form, null);
      new ProfessorSearch(search, (found) => Professors.showBase(form, found)).start();
    }
  }

  // Tells the base unit of the professor of the form, { unit, is_here }, or null while there is no
  // professor. The user may only make this unit the base one of who has another one: the only unit
  // of a professor is always their base one, which another unit replaces
  static showBase(form, base) {
    const { is_base: box } = form.elements;
    const isBase = Boolean(base) && (!base.unit || base.is_here);
    box.checked = isBase;
    box.disabled = !base || isBase;
    form.querySelector('.is_base .hint').textContent = Professors.baseHint(base);
  }

  static baseHint(base) {
    if (!base) {
      return '';
    }
    if (!base.unit) {
      return _('It is their only unit.');
    }
    return base.is_here ? _('To change it, mark it in the other unit.')
      : _('Current base unit: %(unit)s', { unit: base.unit });
  }

  // The ids of the rows of the tables, string[]
  rowIds() {
    return [...this.section.querySelectorAll('tbody tr')].map((row) => row.id);
  }

  // Puts the tables that the server answered to the form of the URL in the place of the current
  // ones, with the same search, unless it hides the row that the form added or changed, which gets
  // the focus
  replace(html, url) {
    const ids = this.rowIds();
    // The parser runs no scripts, and the server wrote the fragment with a template
    const list = new DOMParser().parseFromString(html, 'text/html').querySelector('.professor_list');
    this.section.querySelector('.professor_list').replaceWith(document.adoptNode(list));
    this.setup(this.filter?.input.value);
    const added = document.getElementById(this.rowIds().find((id) => !ids.includes(id)));
    const button = added?.querySelector('.open_form')
      ?? this.section.querySelector(`.open_form[data-url="${CSS.escape(url)}"]`);
    if (button) {
      this.filter?.reveal(button.closest('tr'));
      button.focus();
    }
  }
}
