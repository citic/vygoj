import '../components/question-form.js';

// Page of a course (templates/page.html), e.g. a lesson: its questions (<question-form>) send the
// answers of the user, and the points of the page follow them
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
  }
}

PageManager.main();
