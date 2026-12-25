// The fieldsets of every page (site.js imports it) collapse to their titles and expand again with
// the button of their legend (fieldset_legend of macros.html), whose triangle shows the state. A
// collapsed fieldset (data-collapsed, form.css) sends its fields all the same. The states that the
// user chose are kept in localStorage: by the class of the page and of the fieldset, so they are
// the same in every section or user, and the ones of the assessment schemes of a section, whose
// fieldsets have a ref (section_assessment.html), by section and ref; the refs of the new ones do
// not last, so theirs are not kept, and neither are the ones of the fieldsets with data-unkept.
// What the user must see is never left collapsed: the errors of the server, the field that stops
// the form from being sent, and the target of the fragment of the URL

// Key of localStorage with the states of the fieldsets without ref
const SITE_KEY = 'fieldsets';
// The ref of a stored scheme, rubric, or scale
const STORED_REF = /^[srl]\d+$/;
// Most states kept in a key, the last ones that the user changed
const MAX_STATES = 200;
// The errors of the server in a fieldset
const ERRORS = '.field_error, [aria-invalid="true"]';

/**
 * Expand or collapse the fieldset
 * @param {HTMLFieldSetElement} fieldset
 * @param {boolean} expanded
 */
export default function setExpanded(fieldset, expanded) {
  fieldset.toggleAttribute('data-collapsed', !expanded);
  fieldset.querySelector('legend > .toggle').setAttribute('aria-expanded', String(expanded));
}

// Expands the collapsed fieldset that contains the element, if any
function reveal(element) {
  const fieldset = element?.closest('fieldset[data-collapsed]');
  if (fieldset) {
    setExpanded(fieldset, true);
  }
}

// Expands the fieldset of the fragment of the URL, e.g. #assistants
function revealTarget() {
  reveal(document.getElementById(window.location.hash.slice(1)));
}

// Whether each fieldset is expanded, by its name, in a key of localStorage
class FieldsetStates {
  // Key of localStorage, string
  key;

  // The states that the user chose, Map of string to boolean
  states;

  constructor(key) {
    this.key = key;
    this.states = this.load();
  }

  // Reads the states, checked: localStorage is not trusted
  load() {
    let saved = null;
    try {
      saved = JSON.parse(window.localStorage.getItem(this.key));
    } catch {
      saved = null;
    }
    return new Map((Array.isArray(saved) ? saved.slice(-MAX_STATES) : [])
      .filter((item) => Array.isArray(item) && typeof item[0] === 'string'
        && typeof item[1] === 'boolean'));
  }

  // The state of a fieldset, boolean, or undefined if the user did not choose it
  get(name) {
    return this.states.get(name);
  }

  // Keeps the state of a fieldset, the last one changed at the end
  set(name, expanded) {
    this.states.delete(name);
    this.states.set(name, expanded);
    try {
      window.localStorage.setItem(this.key, JSON.stringify([...this.states].slice(-MAX_STATES)));
    } catch {
      // The browser may block localStorage or have it full: the states last until a reload
    }
  }
}

class FieldsetToggles {
  // The states of each key of localStorage that the page uses, Map of string to FieldsetStates
  stores = new Map();

  start() {
    document.querySelectorAll('fieldset:has(> legend > .toggle)').forEach((fieldset) => {
      const { states, name } = this.placeOf(fieldset);
      const expanded = fieldset.querySelector(ERRORS) ? true : states?.get(name);
      if (expanded !== undefined) {
        setExpanded(fieldset, expanded);
      }
    });
    revealTarget();
    window.addEventListener('hashchange', revealTarget);
    // Listened in the document, so the fieldsets that a script adds collapse too
    document.addEventListener('click', ({ target }) => {
      const fieldset = target.closest('legend > .toggle')?.closest('fieldset');
      if (fieldset) {
        this.toggle(fieldset);
      }
    });
    // Browsers do not send a form with a field that is not valid, and focus it to tell why, but
    // they cannot focus a hidden one, so nothing would happen. The event does not bubble. Scripts
    // that only ask whether a form is valid use :invalid, since checkValidity() sends it too
    document.addEventListener('invalid', ({ target }) => reveal(target), true);
  }

  toggle(fieldset) {
    const expanded = fieldset.hasAttribute('data-collapsed');
    setExpanded(fieldset, expanded);
    const { states, name } = this.placeOf(fieldset);
    states?.set(name, expanded);
  }

  // Where the state of the fieldset is kept: the states of its key and its name in them, or
  // nothing if it is not kept
  placeOf(fieldset) {
    const { ref } = fieldset.dataset;
    if ('unkept' in fieldset.dataset || (ref !== undefined && !STORED_REF.test(ref))) {
      return {};
    }
    const [key, name] = ref === undefined
      ? [SITE_KEY, `${document.querySelector('main').className} ${fieldset.className}`]
      : [`section:${fieldset.form.dataset.section}:assessment`, ref];
    if (!this.stores.has(key)) {
      this.stores.set(key, new FieldsetStates(key));
    }
    return { states: this.stores.get(key), name };
  }
}

// The scripts of the pages are at the end of their body, after the fieldsets
new FieldsetToggles().start();
