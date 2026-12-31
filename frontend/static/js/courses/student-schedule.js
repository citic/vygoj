import WeekGrid from '../week-grid.js';

// The start of the keys of localStorage of the schedule, the same ones for every study plan
const KEY = 'home/schedule';

// Returns the name of the section of an attempt, e.g. CI-0112 001
const nameOf = ({ code, number }) => `${code} ${number}`;

// The schedule of the week of a student below one of their study plans in the home page
// (student_plan_macros.html): the lessons of all their sections in a term, in the color of the
// state of each course, as its box. It starts with the current term. When the student presses a
// course that they took, or the tab of one of the times that they took it, it shows the term of
// that section, which stands out, and then a button goes back to the first one. The server gives
// the terms and their sections (StudentPlan.week_schedule() of students/student_plan.py)
export default class StudentSchedule extends WeekGrid {
  // The times that the student took a course, by their ids: Map<string, { id, code, number,
  // details, state, state_name: string, lessons: number[][] }>
  attempts;

  // The terms, { name: string, attempts: string[] }[], with the ids of their attempts, the one that
  // shows at first, and the one that shows now
  terms;

  firstTerm;

  term;

  // The id of the attempt that the student chose, or null
  chosen = null;

  constructor(plan) {
    super(plan, KEY);
  }

  start() {
    super.start();
    this.section.addEventListener('click', ({ target }) => {
      if (target.closest('.first_term')) {
        this.goBack();
      } else {
        this.chooseCourse(target.closest('.course'));
      }
    });
    // The arrow keys move between the tabs of a course. Their change events do not bubble
    this.section.addEventListener('change', ({ target }) => {
      if (target.matches('.course_tabs')) {
        this.chooseCourse(target.closest('.course'));
      }
    }, { capture: true });
  }

  setup() {
    const { schedule } = this.section.querySelector('.week_schedule').dataset;
    const { attempts, terms, shown } = JSON.parse(schedule);
    this.attempts = new Map(attempts.map((attempt) => [attempt.id, attempt]));
    this.terms = terms;
    this.firstTerm = terms[shown];
    this.term = this.firstTerm;
    super.setup(attempts.flatMap(({ lessons }) => lessons));
    this.show();
  }

  // Shows the term of the time that the student took the course, HTMLElement or null, whose tab is
  // selected. The courses that they did not take change nothing. A section that is in several
  // terms, e.g. an annual one, keeps the one that shows, or else goes to its last one
  chooseCourse(course) {
    const id = course?.querySelector('[data-attempt][aria-selected="true"]')?.dataset.attempt;
    if (id) {
      const terms = this.terms.filter(({ attempts }) => attempts.includes(id));
      this.term = terms.includes(this.term) ? this.term : terms.at(-1);
      this.chosen = id;
      this.show();
      this.uncover(course);
    }
  }

  // Shows the first term again. The button that was pressed hides, so the title takes the focus
  goBack() {
    this.term = this.firstTerm;
    this.chosen = null;
    this.show();
    this.element.querySelector('h4 button').focus();
  }

  // Shows the lessons of the term, with its name and the chosen section in the title, and marks the
  // course of that section in the plan
  show() {
    const attempts = this.term.attempts.map((id) => this.attempts.get(id));
    const chosen = this.attempts.get(this.chosen);
    this.element.querySelector('.chosen_name').textContent = [this.term.name, chosen
      && nameOf(chosen)].filter(Boolean).join(' · ');
    this.element.querySelector('.first_term').hidden = this.term === this.firstTerm;
    this.showLessons(attempts.flatMap((attempt) => attempt.lessons.map((time) => ({
      time,
      name: nameOf(attempt),
      details: attempt.details,
      kind: 'enrolled',
      attempt,
    }))), attempts.filter(({ lessons }) => !lessons.length).map(nameOf));
    this.element.toggleAttribute('data-unscheduled', attempts.every(({ lessons }) => !lessons.length));
    this.section.querySelectorAll('.course').forEach((course) => {
      course.toggleAttribute('data-chosen', chosen !== undefined
        && course.querySelector(`[data-attempt="${CSS.escape(this.chosen)}"]`) !== null);
    });
  }

  // The lesson has the state of its course, which its title tells too
  lessonItem(lesson, line) {
    const item = super.lessonItem(lesson, line);
    const { id, state, state_name: stateName } = lesson.attempt;
    item.dataset.state = state;
    item.toggleAttribute('data-chosen', id === this.chosen);
    item.title = `${item.title} · ${stateName}`;
    return item;
  }
}
