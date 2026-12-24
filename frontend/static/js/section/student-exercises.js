// The Exercises tab of the page of a student for the professor of their section
// (section_student.html): the contents of the course with the progress and the dates of the
// student, as their course page shows them, whose links open the reviews of the student
import ContentsTable from '../course/contents-table.js';
import './student-tabs.js';

function setup() {
  // eslint-disable-next-line no-new -- the table listens to its rows and its search
  new ContentsTable(document.querySelector('.student_page .contents'));
}

// The translations that this module waits for may arrive after the page has loaded
if (document.readyState === 'complete') {
  setup();
} else {
  window.addEventListener('load', setup);
}
