import _ from '../i18n.js';

// Question of a page (templates/question.html): a form that sends the answer of the user to the
// server without leaving the page, so a video of the page keeps playing:
//   <question-form id="question_cursor_count" data-status="open">
//     <form method="post" action="/page/CI0112/cursors/answer">...</form>
//   </question-form>
// The server answers the question in its new state, rendered from the sanitized content of the
// page as the page itself ({html, page_points}), which replaces this element: its marks, the
// explanations of the options chosen, and its attempts left. Without scripts, the form posts and
// the server sends the page again. After each answer, it sends an answer event to the document
// with the new text of the points of the page (detail.pagePoints). Its matrices are tables when
// they fit the question, or else lists of single choices (data-layout of each table.matrix)
class QuestionForm extends HTMLElement {
  connectedCallback() {
    // The form of the question, HTMLFormElement
    this.form = this.querySelector(':scope > form');
    this.form?.addEventListener('submit', (event) => {
      event.preventDefault();
      this.send();
    });
    // The matrices of the question, HTMLTableElement[]
    this.matrices = [...this.querySelectorAll('table.matrix')];
    if (this.matrices.length) {
      // The width of the question when its matrices were laid out, Number
      this.width = 0;
      // Lays out the matrices again when the width of the question changes, ResizeObserver
      this.resizer = new ResizeObserver(([entry]) => {
        if (entry.contentRect.width !== this.width) {
          this.width = entry.contentRect.width;
          this.layOutMatrices();
        }
      });
      this.resizer.observe(this);
    }
  }

  disconnectedCallback() {
    this.resizer?.disconnect();
  }

  // Shows each matrix as a table if it fits in the question, or else as a list of single choices,
  // each item with its categories below it, e.g. in a phone with long texts or many categories
  layOutMatrices() {
    this.matrices.forEach((matrix) => {
      const table = matrix;
      table.dataset.layout = 'table';
      table.dataset.layout = table.scrollWidth > table.clientWidth ? 'list' : 'table';
    });
  }

  // Sends the answer, and shows the question that the server answers, or the error
  async send() {
    const button = this.form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      const response = await fetch(this.form.action, {
        method: 'POST',
        body: new FormData(this.form),
        headers: { Accept: 'application/json' },
      });
      const isJson = response.headers.get('Content-Type')?.startsWith('application/json');
      const answer = isJson ? await response.json() : {};
      if (response.ok && typeof answer.html === 'string') {
        this.replace(answer.html, answer.page_points);
        return;
      }
      this.showError(typeof answer.error === 'string' ? answer.error
        : _('The answer could not be sent, try again later'));
    } catch {
      this.showError(_('The answer could not be sent, try again later'));
    }
    button.disabled = false;
  }

  // Puts the question in the given HTML in the place of this one. The HTML comes from the server,
  // which rendered it with the sanitized content of the page (sanitize.py), as the page itself:
  // the parser does not run scripts, and the CSP blocks inline ones
  replace(html, pagePoints) {
    const parsed = new DOMParser().parseFromString(html, 'text/html');
    const question = parsed.body.querySelector('question-form');
    if (!question) {
      this.showError(_('The answer could not be sent, try again later'));
      return;
    }
    const element = document.adoptNode(question);
    this.replaceWith(element);
    element.querySelector('input:enabled:not([type="hidden"]), button')?.focus();
    // MathJax typesets the formulas of the new question, if it loaded
    window.MathJax?.typesetPromise?.([element]).catch(() => {});
    element.dispatchEvent(new CustomEvent('answer', {
      bubbles: true, detail: { pagePoints: typeof pagePoints === 'string' ? pagePoints : '' },
    }));
  }

  // Shows the error of the last answer below the question
  showError(message) {
    const output = this.form.querySelector('footer > output');
    if (output) {
      output.textContent = message;
    }
  }
}

customElements.define('question-form', QuestionForm);
