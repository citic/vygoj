// The forms of the tabs of the preferences are saved apart, so the page asks before losing the
// changes of one: when the user sends the other, and when they leave the page. A form changed when
// its values are not the ones that it had when the page loaded, whatever the order of the events,
// e.g. a row added and removed again leaves it as it was
export default class UnsavedForms {
  // Values of each form when the page loaded, Map of HTMLFormElement to string
  saved = new Map();

  // Whether a form was sent, so leaving the page asks nothing more, boolean
  leaving = false;

  // Text of the question before sending a form while another one has changes, string
  question;

  constructor(forms, question) {
    this.question = question;
    forms.forEach((form) => {
      // A form that came back with errors has changes that were not saved
      this.saved.set(form, 'unsaved' in form.dataset ? null : UnsavedForms.valuesOf(form));
    });
  }

  // Asks before the forms of the page are sent, and before the page closes
  start() {
    document.addEventListener('submit', (event) => {
      if (event.defaultPrevented) {
        return;
      }
      // eslint-disable-next-line no-alert -- browsers use native dialogs to ask this too
      if (this.losesChanges(event.target, event.submitter) && !window.confirm(this.question)) {
        event.preventDefault();
      } else {
        this.leaving = true;
      }
    });
    window.addEventListener('beforeunload', (event) => {
      if (!this.leaving && [...this.saved.keys()].some((form) => this.hasChanges(form))) {
        event.preventDefault();
      }
    });
    // The browser may bring the page back as it was, after the back button
    window.addEventListener('pageshow', () => { this.leaving = false; });
  }

  // Whether sending the form loses the changes of other ones. A button that sends the form to
  // another place, e.g. Logout, does not save its own changes either
  losesChanges(sent, button) {
    return [...this.saved.keys()].some((form) => (form !== sent || button?.hasAttribute('formaction'))
      && this.hasChanges(form));
  }

  // Changes fields of a form that the server already saved in another way, e.g. the color scheme in
  // the menu of the header, so they are not changes of the user to save
  updateSaved(form, change) {
    const unchanged = !this.hasChanges(form);
    change();
    if (unchanged) {
      this.saved.set(form, UnsavedForms.valuesOf(form));
    }
  }

  hasChanges(form) {
    return this.saved.get(form) !== UnsavedForms.valuesOf(form);
  }

  // The values of the fields of the form as a text, without the empty ones nor the numbers of the
  // rows (phones-3), which change when the user adds and removes them. Browsers may fill the
  // passwords by themselves, so they do not count
  static valuesOf(form) {
    return JSON.stringify([...form.elements]
      .filter((field) => field.name && !['password', 'hidden', 'submit'].includes(field.type))
      .map((field) => [field.name.replace(/-\d+/, ''),
        ['checkbox', 'radio'].includes(field.type) ? field.checked && field.value : field.value])
      .filter(([, value]) => value && value !== '0'));
  }
}
