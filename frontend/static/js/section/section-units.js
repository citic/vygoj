import _ from '../i18n.js';
import ChosenField from '../chosen-field.js';

// The academic units that offer a section, in its form (the section_units of section.html), up to
// data-max: a text field that finds the units of the chosen institution, by their names or
// acronyms, in the server (data-url), as {id, name, place}. A section without institution has no
// units, so the field is disabled
export default class SectionUnits extends ChosenField {
  // The select of the institution, HTMLSelectElement
  institution;

  // The units that the user chose in the other institutions, which come back with them, as
  // {id of the institution: units}
  others = new Map();

  // The id of the institution of the chosen units, empty for none
  current = '';

  constructor(container, institution) {
    super(container, _('Units found'), {
      minLength: 1,
      key: 'units',
      field: 'unit_ids',
      texts: {
        choose: _('Choose a unit in the list, or empty the text'),
        none: _('No unit of the institution has this name or acronym. Ask its administrators to add it.'),
        repeated: _('The unit is already in the list.'),
        more: _('Write more letters to find other units.'),
        failed: _('The units could not be searched. Try again later.'),
        full: _('A section has at most %(max)s academic units.', { max: container.dataset.max }),
      },
    });
    this.institution = institution;
  }

  // Takes the units that the server wrote, which are of the institution that it selected
  start() {
    super.start();
    this.chosenItems = [...this.chosen.children].map((item) => ({
      id: Number(item.querySelector('input').value),
      name: item.querySelector('.name').textContent,
      place: item.dataset.place,
    }));
    this.current = [...this.institution.options].find((option) => option.defaultSelected)?.value
      ?? '';
    this.institution.addEventListener('change', () => this.changeInstitution());
    // The browser may keep another institution when it loads the page again
    this.changeInstitution();
  }

  // Shows the units that the user chose in the institution before, none the first time
  changeInstitution() {
    if (this.institution.value !== this.current) {
      this.others.set(this.current, this.chosenItems);
      this.current = this.institution.value;
      this.chosenItems = this.others.get(this.current) ?? [];
    }
    this.clear();
    this.show();
  }

  // Replaces the units, e.g. by the ones of the last section saved in this browser, which are not
  // trusted
  restore(units) {
    this.chosenItems = (Array.isArray(units) ? units : [])
      .filter((unit) => Number.isInteger(unit?.id) && typeof unit.name === 'string')
      .slice(0, this.max())
      .map(({ id, name, place }) => ({ id, name, place: String(place ?? '') }));
    this.current = this.institution.value;
    if (!this.current) {
      this.chosenItems = [];
    }
    this.show();
  }

  show() {
    super.show();
    this.input.disabled = !this.current || this.isFull();
    this.container.toggleAttribute('data-disabled', !this.current);
  }

  searchUrl(text) {
    return `${this.container.dataset.url}?${new URLSearchParams({ institution: this.current, q: text })}`;
  }
}
