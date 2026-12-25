import _ from '../i18n.js';
import SearchField from '../search-field.js';

// The academic units that offer a section, in its form (the section_units of section.html): a text
// field that finds the units of the chosen institution, by their names or acronyms, in the server
// (data-url), as {id, name, place}. Choosing one adds it to the list before the text, with a button
// that removes it, up to data-max units. Each one goes in a hidden field (unit_ids). A section
// without institution has no units, so the field is disabled
export default class SectionUnits extends SearchField {
  // The element of the field, HTMLElement, the select of the institution, HTMLSelectElement, the
  // list of the chosen units, HTMLUListElement, and the messages, HTMLOutputElement
  container;

  institution;

  chosen;

  state;

  // The chosen units, and the ones that the user chose in the other institutions, which come back
  // with them, as {id of the institution: units}
  units = [];

  others = new Map();

  // The id of the institution of the chosen units, empty for none
  current = '';

  constructor(container, institution) {
    super(container.querySelector('input[type="text"]'), _('Units found'), { minLength: 1, key: 'units' });
    this.container = container;
    this.institution = institution;
    this.chosen = container.querySelector('.chosen');
    this.state = container.querySelector('output');
  }

  // Takes the units that the server wrote, which are of the institution that it selected
  start() {
    super.start();
    this.input.hidden = false;
    this.units = [...this.chosen.children].map((item) => ({
      id: Number(item.querySelector('input').value),
      name: item.querySelector('.name').textContent,
      place: item.dataset.place,
    }));
    this.current = [...this.institution.options].find((option) => option.defaultSelected)?.value
      ?? '';
    this.institution.addEventListener('change', () => this.changeInstitution());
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
    // The browser may keep another institution when it loads the page again
    this.changeInstitution();
  }

  // Shows the units that the user chose in the institution before, none the first time
  changeInstitution() {
    if (this.institution.value !== this.current) {
      this.others.set(this.current, this.units);
      this.current = this.institution.value;
      this.units = this.others.get(this.current) ?? [];
    }
    this.clear();
    this.show();
  }

  // Replaces the units, e.g. by the ones of the last section saved in this browser, which are not
  // trusted
  restore(units) {
    this.units = (Array.isArray(units) ? units : [])
      .filter((unit) => Number.isInteger(unit?.id) && typeof unit.name === 'string')
      .slice(0, this.max())
      .map(({ id, name, place }) => ({ id, name, place: String(place ?? '') }));
    this.current = this.institution.value;
    if (!this.current) {
      this.units = [];
    }
    this.show();
  }

  max() {
    return Number(this.container.dataset.max);
  }

  // Shows the chosen units. The field is enabled while the section may have more
  show() {
    this.chosen.replaceChildren(...this.units.map((unit) => SectionUnits.createItem(unit)));
    const full = this.units.length >= this.max();
    this.input.disabled = !this.current || full;
    this.container.toggleAttribute('data-disabled', !this.current);
    this.state.textContent = full ? _('A section has at most %(max)s academic units.', { max: this.max() }) : '';
  }

  static createItem({ id, name, place }) {
    const item = document.createElement('li');
    item.className = 'unit';
    item.dataset.place = place;
    item.title = place;
    const field = document.createElement('input');
    field.type = 'hidden';
    field.name = 'unit_ids';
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
    button.textContent = 'close';
    item.append(field, text, button);
    return item;
  }

  // Tells the form that the units changed
  changed() {
    this.show();
    this.container.dispatchEvent(new Event('change', { bubbles: true }));
    this.input.focus();
  }

  remove(id) {
    this.units = this.units.filter((unit) => unit.id !== id);
    this.changed();
  }

  // Empties the text, which is valid then
  clear() {
    this.cancel();
    this.input.value = '';
    this.input.setCustomValidity('');
  }

  // A text is not valid: only the units of the list are
  begin(text) {
    this.state.textContent = '';
    this.input.setCustomValidity(text ? _('Choose a unit in the list, or empty the text') : '');
    return text !== '';
  }

  searchUrl(text) {
    return `${this.container.dataset.url}?${new URLSearchParams({ institution: this.current, q: text })}`;
  }

  // Shows the units that have the text, but the chosen ones, with the first one marked, so Enter
  // chooses it
  showItems(text, units, more) {
    const others = units.filter(({ id }) => !this.units.some((unit) => unit.id === id));
    if (!units.length) {
      this.state.textContent = _('No unit of the institution has this name or acronym. Ask its administrators to add it.');
    } else if (!others.length) {
      this.state.textContent = _('The unit is already in the list.');
    } else if (more) {
      this.state.textContent = _('Write more letters to find other units.');
    }
    this.listItems(others);
    if (!this.list.hidden) {
      this.activate(0);
    }
  }

  fail() {
    this.state.textContent = _('The units could not be searched. Try again later.');
  }

  static describe({ name, place }) {
    return [name, place];
  }

  choose({ id, name, place }) {
    this.units = [...this.units, { id, name, place }];
    this.clear();
    this.changed();
  }
}
