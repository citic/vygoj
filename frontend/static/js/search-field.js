// Milliseconds without typing before asking the server, and the longest wait for its answer
const SEARCH_DELAY = 250;
const SEARCH_TIMEOUT = 10000;

// A text field that asks the server for the items that have what the user writes, and lists them
// below it, to choose one: the head of an academic unit (admin/head-search.js), and the units that
// offer a section (section/section-units.js), which extend it. It is a combobox with a list, as the
// ARIA Authoring Practices describe: the focus stays in the field, and the arrow keys walk the
// list. The rules of its list are the ones of .search_field in form.css
export default class SearchField {
  // The field, HTMLInputElement, and the list, HTMLUListElement
  input;

  list;

  // Fewest characters that find items, and the field of the answer of the server that has them
  minLength;

  key;

  // The items of the last answer that the list shows, and the position of the one that the user
  // marked, -1 for none
  items = [];

  active = -1;

  // The timer before a request, and the controller that aborts it
  timer = null;

  controller = null;

  // label is the name of the list for the screen readers
  constructor(input, label, { minLength, key }) {
    this.input = input;
    this.minLength = minLength;
    this.key = key;
    this.list = document.createElement('ul');
    this.list.id = `${input.id}_list`;
    this.list.hidden = true;
    this.list.setAttribute('role', 'listbox');
    this.list.setAttribute('aria-label', label);
  }

  // What each kind of field does ------------------------------------------------------------------

  // Prepares the field for the text that the user wrote, before asking for it. Returns whether to
  // ask
  // begin(text)

  // Returns the URL that finds the text
  // searchUrl(text)

  // Shows the items that the server found with the text. more tells whether there are others
  // showItems(text, items, more)

  // The server did not answer the text
  // fail(text)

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

  // Asks the server for the text of the field, once the user stops typing
  search() {
    this.cancel();
    const text = this.input.value.trim();
    if (this.begin(text) && text.length >= this.minLength) {
      this.timer = setTimeout(() => this.ask(text), SEARCH_DELAY);
    }
  }

  // Forgets the search in progress, and hides the list of the last one
  cancel() {
    clearTimeout(this.timer);
    this.controller?.abort();
    this.controller = null;
    this.showList(false);
  }

  async ask(text) {
    const controller = new AbortController();
    this.controller = controller;
    const timeout = setTimeout(() => controller.abort(), SEARCH_TIMEOUT);
    try {
      const response = await fetch(this.searchUrl(text), { signal: controller.signal });
      const answer = response.ok ? await response.json() : null;
      const items = answer?.[this.key];
      if (!Array.isArray(items)) {
        throw new TypeError('not an answer with items');
      }
      this.showItems(text, items, Boolean(answer.more));
    } catch {
      // Unless another search, or none, took the place of this one
      if (this.controller === controller) {
        this.fail(text);
      }
    } finally {
      clearTimeout(timeout);
    }
  }

  // List ------------------------------------------------------------------------------------------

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

  // Marks the option of the position, which the screen readers read, or none (-1)
  activate(index) {
    this.active = index;
    [...this.list.children].forEach((option, position) => {
      option.setAttribute('aria-selected', String(position === index));
    });
    const option = this.list.children[index];
    if (option) {
      this.input.setAttribute('aria-activedescendant', option.id);
      option.scrollIntoView({ block: 'nearest' });
    } else {
      this.input.removeAttribute('aria-activedescendant');
    }
  }

  // The keys of the list: the arrows walk it, Enter chooses the marked item instead of sending the
  // form, and Escape hides it
  pressKey(event) {
    if (this.list.hidden) {
      return;
    }
    const count = this.items.length;
    if (event.key === 'ArrowDown') {
      this.activate((this.active + 1) % count);
    } else if (event.key === 'ArrowUp') {
      this.activate(this.active > 0 ? this.active - 1 : count - 1);
    } else if (event.key === 'Enter' && this.active >= 0) {
      this.choose(this.items[this.active]);
    } else if (event.key === 'Escape') {
      this.showList(false);
    } else {
      return;
    }
    event.preventDefault();
  }
}
