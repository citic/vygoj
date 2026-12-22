// The fieldsets of the form of the assessment schemes of a section (section_assessment.html), which
// collapse to their legends and expand with the button of their titles (legend .toggle, whose
// triangle shows the state), so the assessment of a complex course stays in order. A collapsed
// fieldset (data-collapsed) sends its fields all the same. The ones of the rubric and the scale of
// VygOJ come collapsed from the server. The states that the professor chose are kept in
// localStorage, by section and by the ref of the fieldset; the refs of the new ones do not last,
// so theirs are not kept. A fieldset with errors of the server is expanded, to show them

// The ref of a stored scheme, rubric, or scale
const STORED_REF = /^[srl]\d+$/;
// Most states kept for a section, the last ones that the professor changed
const MAX_STATES = 200;
// The errors of the server in a fieldset
const ERRORS = '.field_error, [aria-invalid="true"]';

/**
 * Expand or collapse the fieldset
 * @param {HTMLFieldSetElement} fieldset
 * @param {boolean} expanded
 */
export function setExpanded(fieldset, expanded) {
  fieldset.toggleAttribute('data-collapsed', !expanded);
  fieldset.querySelector('legend .toggle').setAttribute('aria-expanded', String(expanded));
}

export default class FieldsetToggles {
  // Key of localStorage with the states of the fieldsets of this section, string
  key;

  // Whether each fieldset that the professor toggled is expanded, by its ref, Map
  states;

  constructor(form) {
    this.key = `section:${form.dataset.section}:assessment`;
    this.states = this.load();
    form.querySelectorAll(':scope > fieldset').forEach((fieldset) => {
      const state = this.states.get(fieldset.dataset.ref);
      if (fieldset.querySelector(ERRORS)) {
        setExpanded(fieldset, true);
      } else if (state !== undefined) {
        setExpanded(fieldset, state);
      }
    });
    form.addEventListener('click', ({ target }) => {
      const fieldset = target.closest('legend .toggle')?.closest('fieldset');
      if (fieldset) {
        this.toggle(fieldset);
      }
    });
  }

  toggle(fieldset) {
    const expanded = fieldset.hasAttribute('data-collapsed');
    setExpanded(fieldset, expanded);
    const { ref } = fieldset.dataset;
    if (STORED_REF.test(ref)) {
      // The last one changed goes at the end
      this.states.delete(ref);
      this.states.set(ref, expanded);
      this.save();
    }
  }

  // Reads the states kept for this section, checked: localStorage is not trusted
  load() {
    let saved = null;
    try {
      saved = JSON.parse(window.localStorage.getItem(this.key));
    } catch {
      saved = null;
    }
    return new Map((Array.isArray(saved) ? saved.slice(-MAX_STATES) : [])
      .filter((item) => Array.isArray(item) && STORED_REF.test(item[0])
        && typeof item[1] === 'boolean'));
  }

  save() {
    try {
      window.localStorage.setItem(this.key, JSON.stringify([...this.states].slice(-MAX_STATES)));
    } catch {
      // The browser may block localStorage or have it full: the states last until a reload
    }
  }
}
