// The monitor of the backends of the administrators (monitor.html): the page refreshes the part
// that changes (monitor_state.html) at the rate of its field, which each refresh asks a sample for
import _ from '../i18n.js';
import { CHECK_EVENT } from '../site.js';

// Milliseconds that a refresh waits for the server, which waits for the backends that are down
const TIMEOUT = 30000;
// Age in seconds of the oldest sample that Refresh now takes: the least one of the server
const NOW = 1;

class Monitor {
  constructor(form) {
    // The controls of the page
    this.form = form; // HTMLFormElement
    this.rate = form.querySelector('#refresh_rate'); // HTMLInputElement
    // The rate of the page when it opened, used while the field has an invalid one
    this.defaultRate = Number(this.rate.defaultValue); // number
    // What a refresh replaces, and why the last one failed
    this.state = document.getElementById('monitor_state'); // HTMLElement
    this.error = document.getElementById('monitor_error'); // HTMLElement
    // The timer of the next refresh
    this.timer = 0; // number
    // Cancels the refresh in progress when another one starts
    this.controller = null; // AbortController | null
  }

  setup() {
    this.form.addEventListener('submit', async (event) => {
      event.preventDefault();
      await this.refresh(NOW);
      // The chart and the icon of the footer show the new sample too
      window.dispatchEvent(new Event(CHECK_EVENT));
    });
    this.form.elements.period.addEventListener('change', () => {
      window.history.replaceState(null, '', `${this.form.action}?${this.params()}`);
      this.refresh(this.seconds());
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

  // The fields of the form, as the query of a URL
  params() {
    return new URLSearchParams(new FormData(this.form));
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
    const params = this.params();
    params.set('max_age', maxAge);
    try {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(TIMEOUT)]);
      const response = await fetch(`${this.form.dataset.stateUrl}?${params}`, { signal });
      if (response.status === 403) {
        // The notice of base.html, with the link to log in again
        document.getElementById('session_ended').hidden = false;
        return;
      }
      if (!response.ok) {
        throw new Error(response.statusText);
      }
      this.show(await response.text());
      this.error.hidden = true;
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

  // Replace the part that changes with its new HTML, whose tables stay open and whose links keep
  // the focus
  show(html) {
    const page = new DOMParser().parseFromString(html, 'text/html');
    const open = [...this.state.querySelectorAll('details[open]')].map(({ id }) => id);
    const active = this.state.contains(document.activeElement) ? document.activeElement : null;
    const place = active?.closest('details')?.id;
    const href = active?.getAttribute('href');
    this.state.replaceChildren(...page.body.childNodes);
    open.forEach((id) => {
      document.getElementById(id).open = true;
    });
    if (href) {
      this.state.querySelector(`a[href="${CSS.escape(href)}"]`)?.focus();
    } else if (place) {
      document.getElementById(place).querySelector('summary').focus();
    }
  }
}

new Monitor(document.getElementById('monitor_form')).setup();
