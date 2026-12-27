// Asks before a form is sent, with the text of a data-confirm attribute: the one of the pressed
// button, the one of the form, or the one of its chosen option (e.g. the status of a user) when it
// differs from the option that the form came with. It is a classic script in the head of the pages
// of logged users (base.html), so it listens before the page has any button. A module runs later,
// and a button pressed meanwhile would act without asking, e.g. delete a user. It listens in the
// document, so the forms that other scripts put in the page ask too (e.g. the search of the
// users, site.js), and after the listeners of the form itself, which may stop it first
(() => {
  /**
   * Return the text to confirm before sending the form, or undefined if it needs no confirmation
   * @param {HTMLFormElement} form
   * @param {HTMLElement|null} button The one that sends the form, null if a script does
   * @returns {string|undefined}
   */
  function questionOf(form, button) {
    const option = [...form.querySelectorAll('input[type="radio"][data-confirm]')]
      .find((input) => input.checked && !input.defaultChecked);
    return button?.dataset.confirm || form.dataset.confirm || option?.dataset.confirm;
  }

  document.addEventListener('submit', (event) => {
    if (event.defaultPrevented) {
      return;
    }
    const question = questionOf(event.target, event.submitter);
    // eslint-disable-next-line no-alert -- a native dialog is enough to confirm a rare action
    if (question && !window.confirm(question)) {
      event.preventDefault();
    }
  });
})();
