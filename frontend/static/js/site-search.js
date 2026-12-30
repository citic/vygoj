// The search of the header of every page (site_header.html), a popover that its button, Ctrl+K, or
// ⌘K in a Mac opens. While the user writes, the server finds the courses, problems, pages, and
// academic units that have the words (menus/site_search.py), as links in groups, and Enter opens
// the marked one, the first one until the user chooses another
import _ from './i18n.js';
import ServerSearch from './server-search.js';

// Fewest characters of a search, the same as in src/menus/site_search.py
const MIN_SEARCH_LENGTH = 2;
// The keys of a Mac are other ones. There, Ctrl+K deletes the rest of the line in the text fields
const IS_MAC = navigator.platform.startsWith('Mac');

class SiteSearch extends ServerSearch {
  // The text whose results the list has
  shownText = '';

  constructor(panel) {
    super(panel.querySelector('input'), MIN_SEARCH_LENGTH);
    this.panel = panel; // HTMLElement with popover
    this.form = panel.querySelector('form'); // HTMLFormElement
    this.list = panel.querySelector('.results'); // HTMLElement
    this.status = panel.querySelector('.status'); // HTMLElement
    // The button of the header, HTMLButtonElement
    this.button = document.querySelector(`.shortcut[popovertarget="${panel.id}"]`);
  }

  start() {
    if (IS_MAC) {
      this.button.title = _('Search (%(keys)s)', { keys: '⌘K' });
    }
    this.input.addEventListener('input', () => this.search());
    this.input.addEventListener('keydown', (event) => {
      if (this.walk(event.key)) {
        event.preventDefault();
      }
    });
    // The pointer marks the result under it, as the arrow keys do
    this.list.addEventListener('pointermove', ({ target }) => {
      const index = this.options().indexOf(target.closest('[role="option"]'));
      if (index >= 0 && index !== this.active) {
        this.activate(index);
      }
    });
    this.form.addEventListener('submit', (event) => {
      event.preventDefault();
      this.open();
    });
    // In a narrow window, the button is in the popover of the menus. The browser would open the
    // search over it, and here it takes its place
    this.button.addEventListener('click', (event) => {
      const menus = this.button.closest(':popover-open');
      if (menus) {
        event.preventDefault();
        menus.hidePopover();
        this.showPanel();
      }
    });
    // The text of the last search stays, and the user may replace it by writing another one
    this.panel.addEventListener('toggle', ({ newState }) => {
      if (newState === 'open' && this.input.value === this.shownText) {
        this.input.select();
      }
    });
    // In the capture phase, before the elements of the page that take the keys
    document.addEventListener('keydown', (event) => this.pressShortcut(event), { capture: true });
    // The user may have written before this script started
    if (this.input.value) {
      this.search();
    }
  }

  // Opens the search with its shortcut, but in the code editors, which have commands that start
  // with the same keys, and under a dialog, which does not let the user leave it
  pressShortcut(event) {
    if (!(IS_MAC ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey)
      || event.altKey || event.shiftKey || event.key.toLowerCase() !== 'k'
      || event.target.closest?.('monaco-editor') || document.querySelector('dialog:modal')) {
      return;
    }
    event.preventDefault();
    this.showPanel();
  }

  // Opens the panel, whose field takes the focus, with its last text selected at once, before the
  // user types
  showPanel() {
    if (!this.panel.matches(':popover-open')) {
      this.panel.showPopover();
    }
    this.input.select();
  }

  // Search ----------------------------------------------------------------------------------------

  // The last results stay while the user writes, so the panel does not blink
  begin(text) {
    if (text.length < this.minLength) {
      this.list.replaceChildren();
      this.showResults('', '');
      return false;
    }
    this.panel.setAttribute('aria-busy', 'true');
    return true;
  }

  searchUrl(text) {
    return `${this.form.action}?${new URLSearchParams({ q: text })}`;
  }

  static async read(response) {
    return new DOMParser().parseFromString(await response.text(), 'text/html');
  }

  showAnswer(text, page) {
    this.list.replaceChildren(...page.querySelectorAll('[role="group"]'));
    this.showResults(text, page.querySelector('.message')?.textContent ?? '');
  }

  fail(text) {
    this.list.replaceChildren();
    this.showResults(text, _('The search failed. Try again later.'));
  }

  // Takes the results of the list as the ones of the text, with a message below them
  showResults(text, message) {
    this.shownText = text;
    this.status.textContent = message;
    this.panel.removeAttribute('aria-busy');
    this.input.setAttribute('aria-expanded', String(this.options().length > 0));
    this.activate(this.options().length ? 0 : -1);
  }

  options() {
    return [...this.list.querySelectorAll('[role="option"]')];
  }

  // Opens the marked result, or asks at once for the ones of a text that has none yet
  open() {
    const text = this.input.value.trim();
    if (text === this.shownText) {
      this.options()[this.active]?.click();
    } else if (text.length >= this.minLength) {
      this.cancel();
      this.ask(text);
    }
  }
}

const panel = document.getElementById('site_search');
if (panel) {
  new SiteSearch(panel).start();
}
