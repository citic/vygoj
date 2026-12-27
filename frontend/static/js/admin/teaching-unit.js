import _ from '../i18n.js';
import SearchField from '../search-field.js';

// The academic unit that teaches a course, in the form of a course of a study plan: a text field
// that finds the units of the institution while the user writes, by their names, acronyms, or
// prefixes, in the server, as {id, name, place}. A hidden field (unit_id) has the id of the chosen
// one, empty while the text is not a unit, which the server refuses. The code of the course chooses
// the unit too, by its first letters (infer()), until the user chooses another one
export default class TeachingUnit extends SearchField {
  // The hidden field, HTMLInputElement, the URL that finds the units, and the units that teach the
  // courses with each prefix, { prefix: { id, name } }
  field;

  url;

  prefixes;

  // The unit that the form had when it opened, { id, name }
  initial;

  // Whether the user wrote or chose a unit here
  isByHand = false;

  constructor({ elements }, url, prefixes) {
    super(elements.unit, _('Units found'), { minLength: 1, key: 'units' });
    this.field = elements.unit_id;
    this.url = url;
    this.prefixes = new Map(Object.entries(prefixes));
    this.initial = { id: this.field.value, name: this.input.value };
  }

  // The first letter that the user writes takes the place of the whole name
  start() {
    super.start();
    this.input.addEventListener('focus', () => this.input.select());
  }

  // Takes the unit that teaches the courses whose code starts with the letters of the given one,
  // e.g. MA of MA-0291, or else the unit that the form had
  infer(code) {
    if (!this.isByHand) {
      const [prefix] = code.trim().toUpperCase().match(/^\p{L}+/u) ?? [''];
      this.take(this.prefixes.get(prefix) ?? this.initial);
    }
  }

  take({ id, name }) {
    this.cancel();
    this.field.value = id;
    this.input.value = name;
  }

  // The text is not a unit until the user chooses it. Without text, the code chooses again
  begin(text) {
    this.field.value = '';
    this.isByHand = text !== '';
    return this.isByHand;
  }

  searchUrl(text) {
    return `${this.url}?${new URLSearchParams({ q: text })}`;
  }

  // Marks the first unit found, so Enter chooses it
  showItems(text, units) {
    this.listItems(units);
    if (!this.list.hidden) {
      this.activate(0);
    }
  }

  // The server tells that the text is not a unit when the user saves
  // eslint-disable-next-line class-methods-use-this -- other fields of this kind show it
  fail() {}

  static describe({ name, place }) {
    return [name, place];
  }

  choose(unit) {
    this.take(unit);
    this.showList(false);
  }
}
