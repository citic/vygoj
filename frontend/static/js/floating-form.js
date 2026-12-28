// A form that floats over the page beside the button that opens it, e.g. the ones of the degrees
// of an academic unit (admin/degrees.js), as the dates of a material (course/deadline-editor.js).
// The form comes from a template, whose id is the data-form of the button, and takes the values of
// its data-values (JSON), or else the ones of the template. An array checks a group of checkboxes.
// It is sent to the data-url of the button when the user presses Save or Enter, while Escape and
// its Cancel button drop it. The server answers with status 400 the errors of the fields, by their
// names, which show in them, with status 409 a question, which the user must accept to send the
// form again, or else an HTML fragment, which the page takes (onSaved)
import _ from './i18n.js';

// Milliseconds to wait for the answer of a save, which fails after them
const SAVE_TIMEOUT = 20000;
// Least pixels between the form and the sides of the window
const MARGIN = 8;

export default class FloatingForm {
  // The button that opened the form, HTMLButtonElement, and the form, HTMLFormElement, or null
  button = null;

  form = null;

  // The token of the requests that change data, string, and the function that takes the fragment
  // that the server answers (string) and the button
  csrfToken;

  onSaved;

  // Prepares each form that opens, a function that takes the HTMLFormElement
  onOpened;

  constructor(csrfToken, onSaved, onOpened = () => {}) {
    this.csrfToken = csrfToken;
    this.onSaved = onSaved;
    this.onOpened = onOpened;
  }

  // Opens the form of the button beside it, in the place of the one that is open, or closes it if
  // it is the same one
  open(button) {
    const isOpen = this.button === button;
    if (this.form?.ariaBusy === 'true') {
      return;
    }
    this.close();
    if (isOpen) {
      return;
    }
    const template = document.getElementById(button.dataset.form);
    this.form = document.importNode(template.content, true).querySelector('form');
    this.button = button;
    button.setAttribute('aria-expanded', true);
    Object.entries(JSON.parse(button.dataset.values ?? '{}'))
      .forEach(([name, value]) => this.setValue(name, value));
    this.form.addEventListener('submit', (event) => {
      event.preventDefault();
      this.send();
    });
    this.form.addEventListener('keydown', (event) => {
      // Unless a field took the key, e.g. to hide its list (search-field.js)
      if (event.key === 'Escape' && !event.defaultPrevented) {
        // The side panel closes with Escape too
        event.stopPropagation();
        this.close(true);
      }
    });
    // The errors of the last save are not the ones of the new values, nor of another try
    this.form.addEventListener('input', () => this.showErrors({}));
    this.form.querySelector('[type="submit"]').addEventListener('click', () => this.showErrors({}));
    this.form.querySelector('.cancel').addEventListener('click', () => this.close(true));
    this.setupDelete();
    // A button inside a box, e.g. the one of a course in a curriculum, opens the form over the box,
    // whose styles are not the ones of the form
    (button.closest('.box') ?? button).parentElement.append(this.form);
    this.onOpened(this.form);
    this.place();
    this.form.elements[0].focus();
    this.form.scrollIntoView({ block: 'nearest' });
  }

  // Shows a value in its field, or the values of an array in a group of checkboxes, which a form
  // may not have
  setValue(name, value) {
    if (Array.isArray(value)) {
      this.form.querySelectorAll(`[type="checkbox"][name="${CSS.escape(name)}"]`)
        .forEach((box) => { box.checked = value.map(String).includes(box.value); });
    } else {
      this.form.elements[name].value = value ?? '';
    }
  }

  // The button of the form that deletes what it edits, if it has one, sends the data-delete-url of
  // the button that opened it, after asking its data-delete-question. A form that adds has neither
  setupDelete() {
    const { deleteUrl, deleteQuestion } = this.button.dataset;
    const button = this.form.querySelector('.delete');
    if (!deleteUrl) {
      button?.remove();
      return;
    }
    button.addEventListener('click', () => {
      // eslint-disable-next-line no-alert -- as the other buttons that delete (confirm.js)
      if (window.confirm(deleteQuestion)) {
        this.showErrors({});
        this.send(deleteUrl);
      }
    });
  }

  // Moves the form into the window, if a side of it is out
  place() {
    this.form.style.setProperty('--shift', 0);
    const { left, right } = this.form.getBoundingClientRect();
    const width = document.documentElement.clientWidth;
    const shift = Math.max(MARGIN - left, 0) || Math.min(width - MARGIN - right, 0);
    this.form.style.setProperty('--shift', `${shift}px`);
  }

  // Removes the form, and gives the focus back to its button if asked to
  close(focus = false) {
    const { button } = this;
    this.form?.remove();
    this.form = null;
    this.button = null;
    button?.removeAttribute('aria-expanded');
    if (focus) {
      button?.focus();
    }
  }

  // Shows the errors in their fields, { name: string }, and removes the others. The ones that are
  // not of a field, or are of a hidden one, whose errors the browser does not show, show in the
  // first one
  showErrors(errors) {
    const { form } = this;
    const fields = [...form.elements].filter((field) => field.name && field.willValidate);
    fields.forEach((field) => field.setCustomValidity(errors[field.name] ?? ''));
    const other = Object.keys(errors).find((name) => !fields.some((field) => field.name === name));
    if (other !== undefined) {
      fields[0].setCustomValidity(errors[other]);
    }
    if (Object.keys(errors).length > 0) {
      form.reportValidity();
    }
  }

  // Sends the form to the URL, once, and gives the answer to the page, or shows its errors. If the
  // server asks something, the form is sent again once the user accepts it, with the values that
  // tell what they accepted, { name: value }
  async send(url = this.button.dataset.url, accepted = {}) {
    const { form, button } = this;
    if (form.ariaBusy === 'true') {
      return;
    }
    form.ariaBusy = 'true';
    const data = new FormData(form);
    Object.entries(accepted).forEach(([name, value]) => data.set(name, value));
    const { html, errors, confirm } = await this.request(url, data);
    form.ariaBusy = 'false';
    if (errors) {
      this.showErrors(errors);
      return;
    }
    if (confirm) {
      // eslint-disable-next-line no-alert -- as the buttons that delete (confirm.js)
      if (window.confirm(confirm.question)) {
        await this.send(url, confirm.values);
      }
      return;
    }
    this.close();
    this.onSaved(html, button);
  }

  // Sends the data (FormData) to the URL, and returns the answer of the server, { html: string },
  // { errors: { name: string } }, or { confirm: { question: string, values: { name: value } } }
  async request(url, body) {
    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: { 'X-CSRFToken': this.csrfToken },
        body,
        signal: AbortSignal.timeout(SAVE_TIMEOUT),
      });
      if (response.ok) {
        return { html: await response.text() };
      }
      if (response.status === 400) {
        const { errors } = await response.json();
        if (errors) {
          return { errors };
        }
      }
      if (response.status === 409) {
        const { confirm } = await response.json();
        if (confirm) {
          return { confirm };
        }
      }
    } catch (error) {
      // The network, the time, or an answer that is not of the server: the same message
    }
    return { errors: { '': _('The change could not be saved. Reload the page and try again.') } };
  }
}
