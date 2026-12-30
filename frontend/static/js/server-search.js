// Milliseconds without typing before asking the server, and the longest wait for its answer
const SEARCH_DELAY = 250;
const SEARCH_TIMEOUT = 10000;

// What the text fields that ask the server for what the user writes share: the requests, only the
// last one of which counts, and the option of the answer that the arrow keys mark while the focus
// stays in the field, as the ARIA Authoring Practices describe for a combobox. SearchField
// (search-field.js) lists the items to choose one, and SiteSearch (site-search.js) links to them
export default class ServerSearch {
  // The field, HTMLInputElement
  input;

  // Fewest characters that find something
  minLength;

  // The position of the option that the user marked, -1 for none
  active = -1;

  // The timer before a request, and the controller that aborts it
  timer = null;

  controller = null;

  constructor(input, minLength) {
    this.input = input;
    this.minLength = minLength;
  }

  // What each kind of search does -----------------------------------------------------------------

  // Prepares the field for the text that the user wrote, before asking for it. Returns whether to
  // ask
  // begin(text)

  // Returns the URL that finds the text
  // searchUrl(text)

  // Returns a promise of what the response has, which rejects if it is not an answer
  // static read(response)

  // Shows what the server found with the text
  // showAnswer(text, answer)

  // The server did not answer the text
  // fail(text)

  // Returns the elements of the options, HTMLElement[]
  // options()

  // Requests --------------------------------------------------------------------------------------

  // Asks the server for the text of the field, once the user stops typing
  search() {
    this.cancel();
    const text = this.input.value.trim();
    if (this.begin(text) && text.length >= this.minLength) {
      this.timer = setTimeout(() => this.ask(text), SEARCH_DELAY);
    }
  }

  // Forgets the search in progress
  cancel() {
    clearTimeout(this.timer);
    this.controller?.abort();
    this.controller = null;
  }

  async ask(text) {
    const controller = new AbortController();
    this.controller = controller;
    const timeout = setTimeout(() => controller.abort(), SEARCH_TIMEOUT);
    try {
      const response = await fetch(this.searchUrl(text), { signal: controller.signal });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      this.showAnswer(text, await this.constructor.read(response));
    } catch {
      // Unless another search, or none, took the place of this one
      if (this.controller === controller) {
        this.fail(text);
      }
    } finally {
      clearTimeout(timeout);
    }
  }

  // Options ---------------------------------------------------------------------------------------

  // Marks the option of the position, which the screen readers read, or none (-1)
  activate(index) {
    this.active = index;
    const options = this.options();
    options.forEach((option, position) => {
      option.setAttribute('aria-selected', String(position === index));
    });
    const option = options[index];
    if (option) {
      this.input.setAttribute('aria-activedescendant', option.id);
      option.scrollIntoView({ block: 'nearest' });
    } else {
      this.input.removeAttribute('aria-activedescendant');
    }
  }

  // Marks the next option or the previous one, if the key is an arrow. Returns whether it is
  walk(key) {
    const { length } = this.options();
    if (key === 'ArrowDown' && length) {
      this.activate((this.active + 1) % length);
    } else if (key === 'ArrowUp' && length) {
      this.activate(this.active > 0 ? this.active - 1 : length - 1);
    } else {
      return false;
    }
    return true;
  }
}
