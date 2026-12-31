import _ from './i18n.js';
import SearchField from './search-field.js';

// A field of several items that the user finds and chooses one by one, e.g. the professors of a
// section (admin/section-professors.js), and the degrees that it is reserved for
// (admin/reserved-degrees.js), which extend it. Choosing an item, {id, name, place}, adds it to its
// list, before the text or below it, as the page has it, with a button that removes it, up to
// data-max items. Each one goes in a hidden field
export default class ChosenField extends SearchField {
  // The element of the field, HTMLElement, the list of the chosen items, HTMLUListElement, and the
  // messages, HTMLOutputElement
  container;

  chosen;

  state;

  // The name of the hidden fields, string, and what the field tells: choose, while the text is not
  // an item, none, repeated, more, and failed, about a search, and full
  field;

  texts;

  // The icon of the buttons that remove an item, string
  icon;

  // The chosen items
  chosenItems = [];

  constructor(container, label, {
    minLength, key, field, texts, icon = 'close',
  }) {
    super(container.querySelector('input[type="text"]'), label, { minLength, key });
    this.container = container;
    this.chosen = container.querySelector('.chosen');
    this.state = container.querySelector('output');
    this.field = field;
    this.texts = texts;
    this.icon = icon;
  }

  start() {
    super.start();
    this.input.hidden = false;
    this.chosen.addEventListener('click', ({ target }) => {
      const button = target.closest('button.remove');
      if (button) {
        this.remove(Number(button.value));
      }
    });
    // A text that is not chosen keeps the form from being sent, so tell it
    this.input.addEventListener('blur', () => {
      if (this.input.value.trim() && !this.state.textContent) {
        this.state.textContent = this.input.validationMessage;
      }
    });
  }

  max() {
    return Number(this.container.dataset.max);
  }

  isFull() {
    return this.chosenItems.length >= this.max();
  }

  // Shows the chosen items. The field is enabled while there may be more
  show() {
    this.chosen.replaceChildren(...this.chosenItems.map((item) => this.createItem(item)));
    this.input.disabled = this.isFull();
    this.state.textContent = this.isFull() ? this.texts.full : '';
  }

  createItem({ id, name, place }) {
    const item = document.createElement('li');
    item.dataset.place = place;
    item.title = place;
    const field = document.createElement('input');
    field.type = 'hidden';
    field.name = this.field;
    field.value = id;
    const text = document.createElement('span');
    text.className = 'name';
    text.textContent = name;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'remove small quiet danger material-symbols-outlined';
    button.value = id;
    button.title = _('Remove');
    button.setAttribute('aria-label', _('Remove %(unit)s', { unit: name }));
    button.textContent = this.icon;
    item.append(field, text, button);
    return item;
  }

  // Tells the form that the items changed
  changed() {
    this.show();
    this.container.dispatchEvent(new Event('change', { bubbles: true }));
    this.input.focus();
  }

  remove(id) {
    this.chosenItems = this.chosenItems.filter((item) => item.id !== id);
    this.changed();
  }

  // Empties the text, which is valid then
  clear() {
    this.cancel();
    this.input.value = '';
    this.input.setCustomValidity('');
  }

  // A text is not valid: only the items of the list are
  begin(text) {
    this.state.textContent = '';
    this.input.setCustomValidity(text ? this.texts.choose : '');
    return text !== '';
  }

  // Shows the items that have the text, but the chosen ones, with the first one marked, so Enter
  // chooses it
  showItems(text, items, more) {
    const others = items.filter(({ id }) => !this.chosenItems.some((item) => item.id === id));
    if (!items.length) {
      this.state.textContent = this.texts.none;
    } else if (!others.length) {
      this.state.textContent = this.texts.repeated;
    } else if (more) {
      this.state.textContent = this.texts.more;
    }
    this.listItems(others);
    if (!this.list.hidden) {
      this.activate(0);
    }
  }

  fail() {
    this.state.textContent = this.texts.failed;
  }

  static describe({ name, place }) {
    return [name, place];
  }

  choose({ id, name, place }) {
    this.chosenItems = [...this.chosenItems, { id, name, place }];
    this.clear();
    this.changed();
  }
}
