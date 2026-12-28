// The monitor of the backends of the administrators (monitor.html): the page refreshes what changes
// (the elements with data-fresh of monitor_state.html) at the rate of its field, which each refresh
// asks a sample for, and asks for the days before today when the administrator wants them
import _ from '../i18n.js';
import { CHECK_EVENT } from '../site.js';
import { drawDays, setupMinuteTip } from './day-charts.js';

// Milliseconds that a request waits for the server, which waits for the backends that are down
const TIMEOUT = 30000;
// Age in seconds of the oldest sample that Refresh now takes: the least one of the server
const NOW = 1;

// Ask for the HTML of a part of the page. Return null if the session ended, after showing the
// notice of base.html, with the link to log in again
async function ask(url, signal) {
  const response = await fetch(url, { signal });
  if (response.status === 403) {
    document.getElementById('session_ended').hidden = false;
    return null;
  }
  if (!response.ok) {
    throw new Error(response.statusText);
  }
  return response.text();
}

// Replace the elements of the page that the HTML has with data-fresh, by their id. A link that has
// the focus keeps it
function update(html) {
  const page = new DOMParser().parseFromString(html, 'text/html');
  page.querySelectorAll('[data-fresh]').forEach((fresh) => {
    const old = document.getElementById(fresh.id);
    if (!old) {
      return;
    }
    const active = old.contains(document.activeElement) ? document.activeElement : null;
    const href = active?.getAttribute('href');
    old.replaceWith(fresh);
    drawDays(fresh);
    if (href) {
      fresh.querySelector(`a[href="${CSS.escape(href)}"]`)?.focus();
    }
  });
}

// The button that shows and hides the days before today of a backend. They do not change, so they
// are asked for once, and again when the day ends
class PastDays {
  // button: its aria-controls has the ids of the charts and the rows of the table. The element
  // after it tells a failure
  constructor(button) {
    this.button = button; // HTMLButtonElement
    this.error = button.nextElementSibling; // HTMLElement
    // The day that was today when the page got them, or null before that
    this.loaded = null; // string | null
    // While the page waits for them, the button does nothing. It is not disabled, or it would lose
    // the focus
    this.loading = false; // boolean
  }

  setup() {
    this.button.addEventListener('click', () => {
      if (!this.loading) {
        this.show(this.button.ariaExpanded !== 'true');
      }
    });
    this.button.disabled = false;
  }

  // The date of today in the page
  static today() {
    return document.getElementById('today_1').dataset.date;
  }

  async show(expanded) {
    if (expanded && !await this.load()) {
      return;
    }
    this.button.ariaExpanded = String(expanded);
    this.button.textContent = expanded ? _('Hide the previous days') : _('Show the previous days');
    this.button.getAttribute('aria-controls').split(' ').forEach((id) => {
      document.getElementById(id).hidden = !expanded;
    });
  }

  // Get the days, unless the page has them. Return whether it has them now
  async load() {
    const today = PastDays.today();
    if (this.loaded === today) {
      return true;
    }
    this.loading = true;
    try {
      const html = await ask(this.button.dataset.url, AbortSignal.timeout(TIMEOUT));
      if (html !== null) {
        update(html);
        this.loaded = today;
        this.error.hidden = true;
      }
    } catch (error) {
      console.error(`previous days failed: ${error.message}`);
      this.error.textContent = _('The previous days could not be loaded. Try again later.');
      this.error.hidden = false;
    } finally {
      this.loading = false;
    }
    return this.loaded === today;
  }

  // After a refresh: the day that was today is one of the previous ones after midnight
  refresh() {
    if (this.button.ariaExpanded === 'true' && !this.loading) {
      this.load();
    }
  }
}

class Monitor {
  constructor(form) {
    // The controls of the page
    this.form = form; // HTMLFormElement
    this.rate = form.querySelector('#refresh_rate'); // HTMLInputElement
    // The rate of the page when it opened, used while the field has an invalid one
    this.defaultRate = Number(this.rate.defaultValue); // number
    // Why the last refresh failed
    this.error = document.getElementById('monitor_error'); // HTMLElement
    // The charts of all the backends, and the buttons of their previous days
    this.days = document.getElementById('load_days'); // HTMLElement
    this.pastDays = [...this.days.querySelectorAll('.past_button')]
      .map((button) => new PastDays(button)); // PastDays[]
    // The timer of the next refresh
    this.timer = 0; // number
    // Cancels the refresh in progress when another one starts
    this.controller = null; // AbortController | null
  }

  setup() {
    drawDays(this.days);
    setupMinuteTip(this.days, document.getElementById('minute_tip'));
    this.pastDays.forEach((past) => past.setup());
    this.form.addEventListener('submit', async (event) => {
      event.preventDefault();
      await this.refresh(NOW);
      // The chart and the icon of the footer show the new sample too
      window.dispatchEvent(new Event(CHECK_EVENT));
    });
    // A new rate counts from now. An invalid one becomes the nearest valid one when the
    // administrator leaves the field
    this.rate.addEventListener('input', () => this.schedule());
    this.rate.addEventListener('change', () => {
      if (this.rate.value !== '' && !this.rate.checkValidity()) {
        const rounded = Math.round(Number(this.rate.value));
        this.rate.value = Math.min(Math.max(rounded, this.rate.min), this.rate.max);
      }
      this.schedule();
    });
    // A page that nobody sees does not ask the backends
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        window.clearTimeout(this.timer);
      } else {
        this.refresh(this.seconds());
      }
    });
    this.schedule();
  }

  // The seconds between refreshes
  seconds() {
    return this.rate.checkValidity() ? Number(this.rate.value) : this.defaultRate;
  }

  // Refresh the page after the rate, instead of when it was going to
  schedule() {
    window.clearTimeout(this.timer);
    if (!document.hidden) {
      this.timer = window.setTimeout(() => this.refresh(this.seconds()), this.seconds() * 1000);
    }
  }

  // Show a sample that is at most maxAge seconds old, then schedule the next refresh. A refresh
  // that takes longer than the rate delays the next one, so they do not pile up
  async refresh(maxAge) {
    window.clearTimeout(this.timer);
    this.controller?.abort();
    const controller = new AbortController();
    this.controller = controller;
    try {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(TIMEOUT)]);
      const html = await ask(`${this.form.dataset.stateUrl}?max_age=${maxAge}`, signal);
      if (html === null) {
        return;
      }
      update(html);
      this.error.hidden = true;
      this.pastDays.forEach((past) => past.refresh());
    } catch (error) {
      // A newer refresh cancelled this one, and schedules the next one
      if (controller.signal.aborted) {
        return;
      }
      console.error(`refresh failed: ${error.message}`);
      this.error.textContent = _('The page could not be refreshed. Its data are not up to date.');
      this.error.hidden = false;
    }
    this.schedule();
  }
}

new Monitor(document.getElementById('monitor_form')).setup();
