// The badge of the menu of deadlines of the header (site_header.html): how many of the exercises
// that the user has not passed close in the next days. A page does not wait for it: the tab keeps
// the last count (sessionStorage), and asks for it again when it is old, while the user sees the
// page, or when a grade changes. The menu brings a new one each time that it opens
import _ from './i18n.js';

// Event of the window when the grade of the user in the exercise of the page changes its level
export const GRADED_EVENT = 'vyg:graded';

// Milliseconds that a count lasts, and to wait for a new one
const LIFETIME = 600000;
const TIMEOUT = 10000;
// Key of sessionStorage with the last count, as {owner, count, asked}: whose it is, as
// storage-owner.js, and when the tab asked for it, in milliseconds
const STORAGE_KEY = 'deadline_count';

export default class DeadlineCount {
  constructor(button) {
    // The button of the menu, whose data-count-url has the count
    this.button = button; // HTMLButtonElement
    this.badge = button.querySelector('.badge'); // HTMLElement
    this.count = 0; // number
    // When the tab asked for the count, 0 if it never did
    this.asked = 0; // number
    // The timer of the next request
    this.timer = 0; // number
  }

  start() {
    this.restore();
    this.show();
    this.schedule();
    // Another grade may change the count only if there is something to pass. The questions of the
    // pages tell each answer (question-form.js)
    const refresh = () => this.count > 0 && this.ask();
    window.addEventListener(GRADED_EVENT, refresh);
    document.addEventListener('answer', refresh);
  }

  // Take the count that the tab keeps, unless it is of another user, or the clock went back
  restore() {
    try {
      const { owner, count, asked } = JSON.parse(window.sessionStorage.getItem(STORAGE_KEY)) ?? {};
      if (owner === document.documentElement.dataset.storageOwner && Number.isInteger(count)
        && asked <= Date.now()) {
        this.count = count;
        this.asked = asked;
      }
    } catch (error) {
      // The browser may block sessionStorage, and then each page asks for the count
      console.error(error);
    }
  }

  // Take a count that the server has just sent, and show it
  take(count) {
    this.count = count;
    this.asked = Date.now();
    try {
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify({
        owner: document.documentElement.dataset.storageOwner, count, asked: this.asked,
      }));
    } catch (error) {
      console.error(error);
    }
    this.show();
    this.schedule();
  }

  show() {
    this.badge.textContent = this.count;
    this.badge.hidden = this.count === 0;
    this.button.setAttribute('aria-label', this.count === 0 ? this.button.title
      : _('%(menu)s, closing soon: %(count)s', { menu: this.button.title, count: this.count }));
  }

  // Ask for the count when the one of the tab is old, or now if it already is
  schedule() {
    window.clearTimeout(this.timer);
    const left = Math.max(this.asked + LIFETIME - Date.now(), 0);
    this.timer = window.setTimeout(() => this.askIfSeen(), left);
  }

  // Ask for the count now, or once the user comes back to the tab
  askIfSeen() {
    if (document.hidden) {
      document.addEventListener('visibilitychange', () => this.schedule(), { once: true });
    } else {
      this.ask();
    }
  }

  // Ask the server for the count. After a failure, the last one stays until the next request
  async ask() {
    let { count } = this;
    try {
      const response = await fetch(this.button.dataset.countUrl, {
        signal: AbortSignal.timeout(TIMEOUT),
      });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      ({ count } = await response.json());
    } catch (error) {
      console.error(`could not count the deadlines: ${error.message}`);
    }
    this.take(count);
  }
}
