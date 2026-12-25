import _ from '../i18n.js';
import SearchField from '../search-field.js';

// Fewest characters that find users, the same as in src/units/head_search.py
const MIN_SEARCH_LENGTH = 2;

// The head of an academic unit in its form (the head_search of academic_unit.html): while the user
// writes a name or an email, a list shows the registered users that have it, found by the server
// (data-url), as {head, fullname, email}, and choosing one leaves their username or email in the
// field, with their full name below. The form is not sent with a text that is not a user
export default class HeadSearch extends SearchField {
  // The element with the field, HTMLElement, and the full name of the chosen user, or why there is
  // none, HTMLOutputElement
  container;

  state;

  // The text of the field that is a user, and their full name
  chosen = { text: '', fullname: '' };

  constructor(container) {
    super(container.querySelector('input'), _('Users found'), { minLength: MIN_SEARCH_LENGTH, key: 'users' });
    this.container = container;
    this.state = container.querySelector('output');
  }

  // The current text of the field is a user if the server wrote their name
  start() {
    super.start();
    if (this.state.textContent) {
      this.chosen = { text: this.input.defaultValue, fullname: this.state.textContent };
    }
    // The browser may keep the text of the field when it loads the page again
    if (this.input.value !== this.chosen.text) {
      this.search();
    }
  }

  // The text is not valid until it is a user
  begin(text) {
    if (!text || text === this.chosen.text) {
      this.accept(text, text ? this.chosen.fullname : '');
      return false;
    }
    this.state.textContent = '';
    this.input.setCustomValidity(_('Choose a person in the list'));
    return true;
  }

  searchUrl(text) {
    return `${this.container.dataset.url}?${new URLSearchParams({ q: text })}`;
  }

  // Shows the users that have the text. A whole username or email is that user, without choosing it
  showItems(text, users, more) {
    const exact = users.find((user) => user.head === text
      || user.email.toLowerCase() === text.toLowerCase());
    if (exact) {
      this.accept(text, exact.fullname);
    } else if (!users.length) {
      this.state.textContent = _('No registered user has this name or email. A person without an account must log in to VygOJ first.');
    } else if (more) {
      this.state.textContent = _('Write more letters to find other people.');
    }
    this.listItems(users, users.length > (exact ? 1 : 0));
  }

  // The server checks the text when the form is sent
  fail() {
    this.input.setCustomValidity('');
  }

  static describe({ head, fullname, email }) {
    return [fullname, email || head];
  }

  // Leaves the user in the field
  choose({ head, fullname }) {
    this.input.value = head;
    this.accept(head, fullname);
    this.showList(false);
  }

  // Takes the text of the field as the user of the full name, or as no user if it is empty
  accept(text, fullname) {
    this.chosen = { text, fullname };
    this.state.textContent = fullname;
    this.input.setCustomValidity('');
    this.input.removeAttribute('aria-invalid');
  }
}
