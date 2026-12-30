// The menus of courses, academic units, and deadlines of the header (site_header.html). They are
// popovers, which open without scripts, with only the link to all the courses or institutions. This
// script asks the server for their lists when they open, so the pages do not wait for them, and
// saves the stars that keep a course or a unit at the start of its menu
import _ from './i18n.js';
import DeadlineCount from './deadline-count.js';
import { setupMaterialDates } from './material-dates.js';

// Milliseconds to wait for a list, or for the server to save a star
const TIMEOUT = 10000;

// Whether the window has room for the menus in the bar, as header.css
const wideWindow = window.matchMedia('(width >= 641px)');

// Return a paragraph with the text, of the class status or error
function message(text, name = 'status') {
  const paragraph = document.createElement('p');
  paragraph.className = name;
  paragraph.textContent = text;
  return paragraph;
}

/** A menu whose list comes from the server */
class ListMenu {
  constructor(menu, count = null) {
    this.menu = menu; // HTMLElement with popover
    // The badge of the menu of deadlines, or null in the others. Its list changes with the time and
    // the grades, so each opening asks for it again, with a new count for the badge
    this.count = count; // DeadlineCount | null
    // The place of the list, whose data-url has it
    this.list = menu.querySelector('.list'); // HTMLElement
    // Whether the list is here, with the last stars in their order
    this.loaded = false; // boolean
    // Whether a request asks for the list
    this.loading = false; // boolean
  }

  start() {
    this.menu.addEventListener('beforetoggle', ({ newState }) => {
      if (newState === 'open') {
        this.load();
      }
    });
    // The user may have opened it before this script started
    if (this.menu.matches(':popover-open')) {
      this.load();
    }
    this.list.addEventListener('click', ({ target }) => {
      const star = target.closest('.star');
      if (star) {
        this.toggle(star);
      }
    });
  }

  // Show the list of the server, unless it is here. The next opening tries again after a failure
  async load() {
    if (this.loaded || this.loading) {
      return;
    }
    this.loading = true;
    if (!this.list.hasChildNodes()) {
      this.list.replaceChildren(message(_('Loading…')));
    }
    try {
      const response = await fetch(this.list.dataset.url, { signal: AbortSignal.timeout(TIMEOUT) });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      this.list.replaceChildren(...page.body.children);
      setupMaterialDates([this.list]);
      this.count?.take(Number(this.list.querySelector('[data-count]').dataset.count));
      this.loaded = this.count === null;
    } catch (error) {
      console.error(`could not load ${this.list.dataset.url}: ${error.message}`);
      this.list.replaceChildren(message(_('The list could not be loaded. Try again later.'), 'error'));
    } finally {
      this.loading = false;
    }
  }

  // Give the star of the button to its course or unit, or take it. The rows stay in their places
  // while the menu is open, and the next opening asks for them in their new order
  async toggle(star) {
    if (star.getAttribute('aria-busy') === 'true') {
      return;
    }
    const starred = star.getAttribute('aria-pressed') !== 'true';
    this.list.querySelector('.error')?.remove();
    star.setAttribute('aria-pressed', starred);
    star.setAttribute('aria-busy', 'true');
    // What the server says when it refuses the star, e.g. because the user gave too many
    let refusal = null;
    try {
      const response = await fetch(star.dataset.url, {
        method: 'POST',
        headers: { 'X-CSRFToken': star.closest('[data-csrf-token]').dataset.csrfToken },
        body: new URLSearchParams({ starred }),
        signal: AbortSignal.timeout(TIMEOUT),
      });
      if (!response.ok) {
        refusal = await response.json().then(({ error }) => error, () => null);
        throw new Error(`HTTP ${response.status}`);
      }
      this.loaded = false;
    } catch (error) {
      console.error(`could not save a star: ${error.message}`);
      star.setAttribute('aria-pressed', !starred);
      this.list.prepend(message(refusal ?? _('The star could not be saved. Try again later.'), 'error'));
    } finally {
      star.removeAttribute('aria-busy');
    }
  }
}

// Only the students of a section have the menu of deadlines
const deadlineButton = document.querySelector('[popovertarget="deadlines_menu"]');
const deadlineCount = deadlineButton && new DeadlineCount(deadlineButton);
deadlineCount?.start();

document.querySelectorAll('.header_menu:has(> .list)').forEach((menu) => {
  new ListMenu(menu, menu.id === 'deadlines_menu' ? deadlineCount : null).start();
});

// The menus that a narrow window opens with a button are a part of the bar in a wide one, e.g.
// after the user turns a tablet
const siteMenus = document.querySelector('.site_menus[popover]');
if (siteMenus) {
  wideWindow.addEventListener('change', () => siteMenus.hidePopover());
}
