// The color scheme in the menu of the user of the header (site_header.html). It applies as soon as
// the user chooses it, and the server saves it for the next pages. The menus need no script: they
// are popovers
import _ from './i18n.js';
import { applyScheme, chosenScheme, onSchemeChange } from './color-scheme.js';

// Milliseconds to wait for the server to save the scheme
const SAVE_TIMEOUT = 10000;

/** The form with a radio button for each color scheme */
class ColorSchemeForm {
  constructor(form) {
    this.form = form; // HTMLFormElement
    // The place of the errors
    this.output = form.querySelector('.error'); // HTMLOutputElement
    // True while a request saves a scheme
    this.saving = false; // boolean
  }

  start() {
    this.showChosen();
    this.form.hidden = false;
    this.form.addEventListener('change', () => {
      applyScheme(this.scheme());
      this.save();
    });
    // The preferences page shows a scheme before saving it
    onSchemeChange(() => this.showChosen());
  }

  // Return the scheme of the pressed button
  scheme() {
    return new FormData(this.form).get('color_scheme');
  }

  showChosen() {
    this.form.elements.color_scheme.value = chosenScheme();
  }

  // Save the scheme of the form. The keyboard may go over several ones quickly, so there is one
  // request at once, and the last scheme is the one that stays
  async save() {
    if (this.saving) {
      return;
    }
    this.saving = true;
    this.output.value = '';
    let sent;
    try {
      do {
        sent = this.scheme();
        // eslint-disable-next-line no-await-in-loop -- the requests must arrive in order
        await this.send();
      } while (sent !== this.scheme());
    } catch (error) {
      console.error(`could not save the color scheme: ${error.message}`);
      this.output.value = _('The color scheme could not be saved, so it stays only in this page.');
    } finally {
      this.saving = false;
    }
  }

  async send() {
    const response = await fetch(this.form.action, {
      method: 'POST',
      body: new FormData(this.form),
      signal: AbortSignal.timeout(SAVE_TIMEOUT),
    });
    if (!response.ok) {
      throw new Error(`status ${response.status}`);
    }
  }
}

const form = document.querySelector('.site_header .color_scheme');
if (form) {
  new ColorSchemeForm(form).start();
}
