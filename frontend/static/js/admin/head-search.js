import _ from '../i18n.js';

// Fewest characters that find users, the same as in src/units/head_search.py
const MIN_SEARCH_LENGTH = 2;
// Milliseconds without typing before asking the server, and the longest wait for its answer
const SEARCH_DELAY = 250;
const SEARCH_TIMEOUT = 10000;

// The head of an academic unit in its form (the head_search of academic_unit.html): while the user
// writes a name or an email, a list shows the registered users that have it, found by the server
// (data-url), and choosing one leaves their username in the field, with their full name below. The
// form is not sent with a text that is not a user. It is a combobox with a list, as the ARIA
// Authoring Practices describe: the focus stays in the field, and the arrow keys walk the list
export default class HeadSearch {
  // The element with the field, HTMLElement, the field, HTMLInputElement, the full name of the
  // chosen user, or why there is none, HTMLOutputElement, and the list, HTMLUListElement
  container;

  input;

  state;

  list;

  // The users of the last answer, as [{username, fullname, email}], and the position of the one
  // that the arrow keys marked, -1 for none
  users = [];

  active = -1;

  // The text of the field that is a user, and their full name
  chosen = { text: '', fullname: '' };

  // The timer before a request, and the controller that aborts it
  timer = null;

  controller = null;

  constructor(container) {
    this.container = container;
    this.input = container.querySelector('input');
    this.state = container.querySelector('output');
    this.list = document.createElement('ul');
    this.list.id = `${this.input.id}_list`;
    this.list.hidden = true;
    this.list.setAttribute('role', 'listbox');
    this.list.setAttribute('aria-label', _('Users found'));
  }

  // Makes the field a combobox, whose current text is a user if the server wrote their name
  start() {
    this.input.after(this.list);
    this.input.setAttribute('role', 'combobox');
    this.input.setAttribute('aria-autocomplete', 'list');
    this.input.setAttribute('aria-controls', this.list.id);
    this.input.setAttribute('aria-expanded', 'false');
    if (this.state.textContent) {
      this.chosen = { text: this.input.defaultValue, fullname: this.state.textContent };
    }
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
        this.choose(this.users[Number(option.dataset.index)]);
      }
    });
    // The browser may keep the text of the field when it loads the page again
    if (this.input.value !== this.chosen.text) {
      this.search();
    }
  }

  // Asks the server for the users of the text of the field, once the user stops typing. The text is
  // not valid until it is one of them
  search() {
    clearTimeout(this.timer);
    this.controller?.abort();
    this.showList(false);
    const text = this.input.value.trim();
    if (!text || text === this.chosen.text) {
      this.accept(text, text ? this.chosen.fullname : '');
      return;
    }
    this.state.textContent = '';
    this.input.setCustomValidity(_('Choose a person in the list'));
    if (text.length >= MIN_SEARCH_LENGTH) {
      this.timer = setTimeout(() => this.ask(text), SEARCH_DELAY);
    }
  }

  async ask(text) {
    const controller = new AbortController();
    this.controller = controller;
    const timeout = setTimeout(() => controller.abort(), SEARCH_TIMEOUT);
    try {
      const response = await fetch(`${this.container.dataset.url}?${new URLSearchParams({ q: text })}`, { signal: controller.signal });
      const answer = response.ok ? await response.json() : null;
      if (!Array.isArray(answer?.users)) {
        throw new TypeError('not an answer with users');
      }
      this.showUsers(text, answer.users, Boolean(answer.more));
    } catch {
      // Without an answer to this text, the server checks it when the form is sent
      if (this.controller === controller && this.input.value.trim() === text) {
        this.input.setCustomValidity('');
      }
    } finally {
      clearTimeout(timeout);
    }
  }

  // Shows the users that have the text. A whole username or email is that user, without choosing it
  showUsers(text, users, more) {
    this.users = users;
    this.active = -1;
    this.list.replaceChildren(...users.map((user, index) => this.createOption(user, index)));
    const exact = users.find((user) => user.username === text
      || user.email.toLowerCase() === text.toLowerCase());
    if (exact) {
      this.accept(text, exact.fullname);
    } else if (!users.length) {
      this.state.textContent = _('No registered user has this name or email. A person without an account must log in to VygOJ first.');
    } else if (more) {
      this.state.textContent = _('Write more letters to find other people.');
    }
    this.showList(users.length > (exact ? 1 : 0) && document.activeElement === this.input);
  }

  createOption(user, index) {
    const option = document.createElement('li');
    option.id = `${this.list.id}_${index}`;
    option.dataset.index = index;
    option.setAttribute('role', 'option');
    option.setAttribute('aria-selected', 'false');
    const name = document.createElement('span');
    name.className = 'fullname';
    name.textContent = user.fullname;
    const email = document.createElement('small');
    email.className = 'email';
    email.textContent = user.email || user.username;
    option.append(name, ' ', email);
    return option;
  }

  // Leaves the user in the field
  choose(user) {
    this.input.value = user.username;
    this.accept(user.username, user.fullname);
    this.showList(false);
  }

  // Takes the text of the field as the user of the full name, or as no user if it is empty
  accept(text, fullname) {
    this.chosen = { text, fullname };
    this.state.textContent = fullname;
    this.input.setCustomValidity('');
    this.input.removeAttribute('aria-invalid');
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

  // The keys of the list: the arrows walk it, Enter chooses the marked user instead of sending the
  // form, and Escape hides it
  pressKey(event) {
    if (this.list.hidden) {
      return;
    }
    const count = this.users.length;
    if (event.key === 'ArrowDown') {
      this.activate((this.active + 1) % count);
    } else if (event.key === 'ArrowUp') {
      this.activate(this.active > 0 ? this.active - 1 : count - 1);
    } else if (event.key === 'Enter' && this.active >= 0) {
      this.choose(this.users[this.active]);
    } else if (event.key === 'Escape') {
      this.showList(false);
    } else {
      return;
    }
    event.preventDefault();
  }
}
