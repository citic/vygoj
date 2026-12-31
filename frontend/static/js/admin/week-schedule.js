import _ from '../i18n.js';
import WeekGrid, { overlap } from '../week-grid.js';

// The start of the keys of localStorage of the schedule, the same ones for every offer, and the one
// with the kinds of courses that it shows, separated by spaces
const KEY = 'offers/schedule';
const PARTS_KEY = `${KEY}/parts`;
// The kinds that show until the user chooses others: the ones that should not clash
const DEFAULT_PARTS = 'neighbors corequisites';

// Whether a lesson of the section is at the same time as one of each of the others, so a student
// who takes it can take none of them. A section without lessons, e.g. a virtual one, clashes with
// none
const clashesWithAll = (section, others) => others.length > 0 && others.every((other) => section
  .lessons.some((lesson) => other.lessons.some((otherLesson) => overlap(lesson, otherLesson))));

// Returns the name of a section, or of a course without it
const nameOf = (course, section) => `${course.code} ${section?.number ?? course.name}`;

// The schedule of the week of an offer of courses (offered_section_macros.html): the lessons of the
// section that the user chose in its table or curriculum (offered-sections.js), or the ones of all
// the sections of the chosen course, with the lessons of other courses that should not be at the
// same time, which the buttons show: the ones of the same term of the plan, its neighbors, and the
// corequisites. The server tells them in each answer (offers/week_schedule.py). It marks the
// lessons that clash with the chosen ones, and warns about the neighbors whose sections clash all,
// since a student cannot take both courses
export default class WeekSchedule extends WeekGrid {
  // The courses of the offer, by their ids: Map<number, { id, code, name, neighbors: number[],
  // corequisites: number[], sections: { id, number, details, lessons: number[][] }[] }>
  courses = new Map();

  // The chosen course and its section, { course, section: number }, without section for all the
  // ones of the course, or null until the user chooses one
  chosen = null;

  constructor(section) {
    super(section, KEY);
  }

  start() {
    super.start();
    this.section.addEventListener('click', ({ target }) => {
      const button = target.closest('.week_schedule [data-part]');
      if (button) {
        button.setAttribute('aria-pressed', button.ariaPressed !== 'true');
        window.localStorage.setItem(PARTS_KEY, this.parts().join(' '));
        this.show();
      }
    });
  }

  // Prepares the schedule that the section has now, for the course or section that was chosen
  setup() {
    const { courses } = this.section.querySelector('.week_schedule').dataset;
    this.courses = new Map(JSON.parse(courses).map((course) => [course.id, course]));
    super.setup([...this.courses.values()].flatMap(({ sections }) => sections)
      .flatMap(({ lessons }) => lessons));
    const parts = (window.localStorage.getItem(PARTS_KEY) ?? DEFAULT_PARTS).split(' ');
    this.element.querySelectorAll('[data-part]').forEach((button) => {
      button.setAttribute('aria-pressed', parts.includes(button.dataset.part));
    });
    this.show();
  }

  // What shows ------------------------------------------------------------------------------------

  // Shows the course of the given id with one of its sections, or with all of them without its id.
  // Numbers or their texts
  choose(course, section) {
    const chosen = { course: Number(course), section: Number(section ?? 0) };
    if (chosen.course !== this.chosen?.course || chosen.section !== this.chosen?.section) {
      this.chosen = chosen;
      this.show();
    }
  }

  // The kinds of courses that the pressed buttons show, string[]
  parts() {
    return [...this.element.querySelectorAll('[data-part][aria-pressed="true"]')]
      .map(({ dataset }) => dataset.part);
  }

  // The chosen course, or undefined if the offer no longer has it, and its chosen section, or null
  // if all of them are, also after the chosen one is deleted
  chosenOnes() {
    const course = this.courses.get(this.chosen?.course);
    const section = course?.sections.find(({ id }) => id === this.chosen.section) ?? null;
    return { course, section, sections: section ? [section] : course?.sections ?? [] };
  }

  // Shows the chosen course or section
  show() {
    const { course, section, sections } = this.chosenOnes();
    this.element.toggleAttribute('data-empty', !course);
    this.element.querySelector('.chosen_name').textContent = course ? nameOf(course, section) : '';
    if (course) {
      // The chosen course shows all its sections
      this.element.querySelector('[data-part="same"]').disabled = !section;
      const shown = this.shownSections(course, sections);
      this.showLessons(WeekSchedule.lessonsOf(shown, sections), shown
        .filter((item) => !item.section.lessons.length)
        .map((item) => nameOf(item.course, item.section)));
      this.showClashes(course, section, sections);
    }
  }

  // The chosen sections and the ones that the pressed buttons show with them, { course, section,
  // kind: string }[]. A neighbor that is a corequisite too shows as a corequisite if both show
  shownSections(course, sections) {
    const shown = new Map(sections
      .map((section) => [section.id, { course, section, kind: 'chosen' }]));
    const ids = {
      same: [course.id], corequisites: course.corequisites, neighbors: course.neighbors,
    };
    const parts = this.parts();
    Object.keys(ids).filter((kind) => parts.includes(kind)).forEach((kind) => {
      ids[kind].map((id) => this.courses.get(id)).forEach((other) => {
        other.sections.filter(({ id }) => !shown.has(id)).forEach((section) => {
          shown.set(section.id, { course: other, section, kind });
        });
      });
    });
    return [...shown.values()];
  }

  // The lessons of the shown sections, as the ones of WeekGrid. The ones that clash belong to
  // sections that nobody can take with the chosen ones
  static lessonsOf(shown, chosen) {
    const times = chosen.flatMap(({ lessons }) => lessons);
    return shown.flatMap(({ course, section, kind }) => {
      const mayClash = ['neighbors', 'corequisites'].includes(kind)
        && clashesWithAll(section, chosen);
      return section.lessons.map((time) => ({
        time,
        name: nameOf(course, section),
        details: section.details,
        kind,
        isClash: mayClash && times.some((other) => overlap(time, other)),
      }));
    });
  }

  // Warns who manages the unit about the neighbors that no student can take with the chosen
  // section, or with any section of the chosen course, whatever the buttons show
  showClashes(course, section, sections) {
    const list = this.element.querySelector('.clashes');
    if (!list) {
      return;
    }
    const clashes = course.neighbors.map((id) => this.courses.get(id)).filter((other) => other
      .sections.length && other.sections.every((item) => clashesWithAll(item, sections)));
    list.replaceChildren(...clashes.map(({ code }) => {
      const names = {
        number: section?.number,
        name: course.code,
        other: code,
      };
      const item = document.createElement('li');
      item.textContent = section
        ? _('Section %(number)s of %(name)s clashes with every section of %(other)s.', names)
        : _('Every section of %(name)s clashes with every section of %(other)s.', names);
      return item;
    }));
  }
}
