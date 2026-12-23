import '../components/question-form.js';
import { whenClosed } from '../material-dates.js';

// Page of a course (templates/page.html), e.g. a lesson: its questions (<question-form>) send the
// answers of the user, and the points of the page follow them. In the review of a student by their
// professor, the questions are read only, and a button shows their answer keys
class PageManager {
  static main() {
    // The points that the answers of the user earned, HTMLParagraphElement, missing in pages
    // without questions
    const points = document.getElementById('page_points');
    document.addEventListener('answer', ({ detail }) => {
      if (points && detail.pagePoints) {
        points.textContent = detail.pagePoints;
      }
    });
    PageManager.setupAnswerKeys(document.getElementById('answer_keys'));
    whenClosed(PageManager.close);
  }

  // The deadline of the page passed: its questions take no more answers, which the server rejects
  static close() {
    document.querySelectorAll('question-form').forEach((question) => {
      question.querySelectorAll('input:not([type="hidden"])').forEach((input) => {
        input.disabled = true;
      });
      question.querySelectorAll('footer > :is([type="submit"], .attempts)')
        .forEach((element) => element.remove());
    });
  }

  // Shows the button of the answer keys of a review, if the page has it, which shows them while it
  // is pressed (pages.css), with an open eye, and hides them with a closed one
  static setupAnswerKeys(button) {
    if (!button) {
      return;
    }
    button.hidden = false;
    button.addEventListener('click', () => {
      const shown = button.ariaPressed !== 'true';
      button.ariaPressed = String(shown);
      button.querySelector('.material-symbols-outlined').textContent = shown
        ? 'visibility' : 'visibility_off';
    });
  }
}

PageManager.main();
