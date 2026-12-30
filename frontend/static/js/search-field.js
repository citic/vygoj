import ServerSearch from './server-search.js';

// A text field that asks the server for the items that have what the user writes, and lists them
// below it, to choose one: the head of an academic unit (admin/head-search.js), and the units that
// offer a section (section/section-units.js), which extend it. It is a combobox with a list, as the
// ARIA Authoring Practices describe: the focus stays in the field, and the arrow keys walk the
// list. The rules of its list are the ones of .search_field in form.css
export default class SearchField extends ServerSearch {
  // The list, HTMLUListElement
  list;

  // The field of the answer of the server that has the items
  key;

  // The items of the last answer that the list shows
  items = [];

  // label is the name of the list for the screen readers
  constructor(input, label, { minLength, key }) {
    super(input, minLength);
    this.key = key;
    this.list = document.createElement('ul');
    this.list.id = `${input.id}_list`;
    this.list.hidden = true;
    this.list.setAttribute('role', 'listbox');
    this.list.setAttribute('aria-label', label);
  }

  // What each kind of field does ------------------------------------------------------------------

  // Besides begin(text), searchUrl(text), and fail(text) of ServerSearch

  // Shows the items that the server found with the text. more tells whether there are others
  // showItems(text, items, more)

  // Takes the item that the user chose in the list
  // choose(item)

  // Returns the name of the item, and the text that tells it from others with the same name
  // static describe(item)

  // Search ----------------------------------------------------------------------------------------

  // Makes the field a combobox
  start() {
    this.input.after(this.list);
    this.input.setAttribute('role', 'combobox');
    this.input.setAttribute('aria-autocomplete', 'list');
    this.input.setAttribute('aria-controls', this.list.id);
    this.input.setAttribute('aria-expanded', 'false');
    this.input.addEventListener('input', () => this.search());
    this.input.addEventListener('focus', () => {
      if (!this.input.validity.valid) {
        this.search();
      }
    });
    this.input.addEventListener('blur', () => this.showList(false));
    this.input.addEventListener('keydown', (event) => this.pressKey(event));
    // A click on an option must not take the focus from the field, which would hide the list
    this.list.addEventListener('mousedown', (event) => event.preventDefault());
    this.list.addEventListener('click', ({ target }) => {
      const option = target.closest('[role="option"]');
      if (option) {
        this.choose(this.items[Number(option.dataset.index)]);
      }
    });
  }

  // Forgets the search in progress, and hides the list of the last one
  cancel() {
    super.cancel();
    this.showList(false);
  }

  static read(response) {
    return response.json();
  }

  showAnswer(text, answer) {
    const items = answer?.[this.key];
    if (!Array.isArray(items)) {
      throw new TypeError('not an answer with items');
    }
    this.showItems(text, items, Boolean(answer.more));
  }

  // List ------------------------------------------------------------------------------------------

  options() {
    return [...this.list.children];
  }

  // Lists the items if the user is still in the field. shown tells whether the user has something
  // to choose
  listItems(items, shown = items.length > 0) {
    this.items = items;
    this.list.replaceChildren(...items.map((item, index) => this.createOption(item, index)));
    this.showList(shown && document.activeElement === this.input);
  }

  createOption(item, index) {
    const option = document.createElement('li');
    option.id = `${this.list.id}_${index}`;
    option.dataset.index = index;
    option.setAttribute('role', 'option');
    option.setAttribute('aria-selected', 'false');
    const [name, detail] = this.constructor.describe(item);
    const title = document.createElement('span');
    title.className = 'name';
    title.textContent = name;
    const small = document.createElement('small');
    small.className = 'detail';
    small.textContent = detail;
    option.append(title, ' ', small);
    return option;
  }

  showList(visible) {
    this.list.hidden = !visible;
    this.input.setAttribute('aria-expanded', String(visible));
    if (!visible) {
      this.activate(-1);
    }
  }

  // The keys of the list: the arrows walk it, Enter chooses the marked item instead of sending the
  // form, and Escape hides it
  pressKey(event) {
    if (this.list.hidden) {
      return;
    }
    if (event.key === 'Enter' && this.active >= 0) {
      this.choose(this.items[this.active]);
    } else if (event.key === 'Escape') {
      this.showList(false);
    } else if (!this.walk(event.key)) {
      return;
    }
    event.preventDefault();
  }
}
