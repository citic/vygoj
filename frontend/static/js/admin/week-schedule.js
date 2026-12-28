import _ from '../i18n.js';
import transposeButton from '../transpose-button.js';

// The keys of localStorage with the kinds of courses that the schedule shows, separated by spaces,
// whether the user folded it (yes), and where its days are (rows, the first ones, or columns), the
// same ones for every offer
const PARTS_KEY = 'offers/schedule/parts';
const FOLDED_KEY = 'offers/schedule/folded';
const DAYS_KEY = 'offers/schedule/days';
// The kinds that show until the user chooses others: the ones that should not clash
const DEFAULT_PARTS = 'neighbors corequisites';
// The hours that the schedule has at least, which other lessons extend
const FIRST_HOUR = 7;
const LAST_HOUR = 21;

// Returns the hour of the minutes since midnight, e.g. 9:00, as the schedules of the sections
const timeOf = (minutes) => `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}`;

// Whether two lessons, [day, start, end], are at the same time at some moment
const overlap = ([day, start, end], [otherDay, otherStart, otherEnd]) => day === otherDay
  && start < otherEnd && otherStart < end;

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
export default class WeekSchedule {
  // The part of the page with the views of the offer, HTMLElement, and the schedule inside it,
  // which the server answers again after each change
  section;

  element;

  // The courses of the offer, by their ids: Map<number, { id, code, name, neighbors: number[],
  // corequisites: number[], sections: { id, number, details, lessons: number[][] }[] }>
  courses = new Map();

  // The chosen course and its section, { course, section: number }, without section for all the
  // ones of the course, or null until the user chooses one
  chosen = null;

  constructor(section) {
    this.section = section;
  }

  start() {
    this.section.addEventListener('click', ({ target }) => {
      const button = target.closest('.week_schedule button');
      if (button?.dataset.part) {
        button.setAttribute('aria-pressed', button.ariaPressed !== 'true');
        window.localStorage.setItem(PARTS_KEY, this.parts().join(' '));
        this.show();
      } else if (button?.matches('.transpose')) {
        this.transpose();
      } else if (button) {
        window.localStorage.setItem(FOLDED_KEY, button.ariaExpanded === 'true' ? 'yes' : '');
        this.fold();
      }
    });
  }

  // Prepares the schedule that the section has now, for the course or section that was chosen
  setup() {
    this.element = this.section.querySelector('.week_schedule');
    this.courses = new Map(JSON.parse(this.element.dataset.courses)
      .map((course) => [course.id, course]));
    const parts = (window.localStorage.getItem(PARTS_KEY) ?? DEFAULT_PARTS).split(' ');
    this.element.querySelectorAll('[data-part]').forEach((button) => {
      button.setAttribute('aria-pressed', parts.includes(button.dataset.part));
    });
    this.element.hidden = false;
    this.setHours();
    this.orient();
    this.fold();
    this.show();
  }

  // Shows only the title if the user folded the schedule
  fold() {
    const isFolded = window.localStorage.getItem(FOLDED_KEY) === 'yes';
    this.element.querySelector('h4 button').setAttribute('aria-expanded', !isFolded);
    this.element.querySelector('.week').hidden = isFolded;
  }

  // Puts the days in the rows or in the columns, as the user chose, with the button that transposes
  // them in the corner
  orient() {
    const inColumns = window.localStorage.getItem(DAYS_KEY) === 'columns';
    this.element.dataset.days = inColumns ? 'columns' : 'rows';
    this.element.querySelector('.corner').replaceChildren(transposeButton(inColumns
      ? _('Show the days in the rows') : _('Show the days in the columns')));
  }

  // Puts the days in the columns and the hours in the rows, or the other way around, and keeps the
  // focus on the button
  transpose() {
    window.localStorage.setItem(DAYS_KEY, this.element.dataset.days === 'rows' ? 'columns' : 'rows');
    this.orient();
    this.element.querySelector('.transpose').focus();
  }

  // Gives the days the hours of all the lessons of the offer, so choosing others does not move them
  setHours() {
    const times = [...this.courses.values()].flatMap(({ sections }) => sections)
      .flatMap(({ lessons }) => lessons);
    this.firstHour = Math.min(FIRST_HOUR, ...times.map(([, start]) => Math.floor(start / 60)));
    this.lastHour = Math.max(LAST_HOUR, ...times.map(([, , end]) => Math.ceil(end / 60)));
    const count = this.lastHour - this.firstHour;
    const hours = Array.from({ length: count }, (_value, index) => {
      const hour = document.createElement('span');
      hour.className = 'hour';
      hour.textContent = timeOf((this.firstHour + index) * 60);
      return hour;
    });
    this.element.style.setProperty('--hours', count);
    this.element.querySelector('.hours').replaceChildren(...hours);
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
      const lessons = WeekSchedule.lessonsOf(shown, sections);
      this.element.querySelectorAll('.day').forEach((day) => {
        const number = Number(day.dataset.day);
        this.showDay(day, lessons.filter(({ time }) => time[0] === number));
      });
      this.showUnscheduled(shown);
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

  // The lessons of the shown sections, { time: number[], name, details, kind: string, isClash:
  // boolean }[]. The ones that clash belong to sections that nobody can take with the chosen ones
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

  // Shows the lessons in the row or column of a day. Each one takes the first line where no other
  // one is at its time, the chosen ones first, but narrow pages and screen readers read them by
  // their hours
  showDay(day, lessons) {
    const lines = [];
    const items = lessons.map((lesson) => {
      const free = lines.findIndex((line) => !line.some((other) => overlap(lesson.time, other)));
      const line = free < 0 ? lines.length : free;
      (lines[line] ??= []).push(lesson.time);
      return { start: lesson.time[1], item: this.lessonItem(lesson, line) };
    });
    day.style.setProperty('--lines', Math.max(lines.length, 1));
    day.querySelector('.day_lessons').replaceChildren(...items.sort((a, b) => a.start - b.start).map(({ item }) => item));
  }

  // Returns the element of a lesson, HTMLLIElement, in a line of its day
  lessonItem({
    time: [, start, end], name, details, kind, isClash,
  }, line) {
    const item = document.createElement('li');
    item.className = 'week_lesson';
    item.dataset.kind = kind;
    item.toggleAttribute('data-clash', isClash);
    const place = (minutes) => (minutes / 60 - this.firstHour) / (this.lastHour - this.firstHour);
    item.style.setProperty('--start', place(start));
    item.style.setProperty('--end', place(end));
    item.style.setProperty('--line', line);
    const texts = Object.entries({
      time: `${timeOf(start)}-${timeOf(end)}`,
      name,
      clash: isClash ? _('Clash') : '',
      details,
    }).filter(([, text]) => text);
    item.title = texts.map(([, text]) => text).join(' · ');
    texts.forEach(([type, text]) => {
      const span = document.createElement('span');
      span.className = type;
      span.textContent = text;
      item.append(span, ' ');
    });
    return item;
  }

  // Names the sections that would show if they had lessons
  showUnscheduled(shown) {
    const names = shown.filter(({ section }) => !section.lessons.length)
      .map(({ course, section }) => nameOf(course, section));
    this.element.querySelector('.unscheduled').textContent = names.length
      ? _('Without schedule: %(sections)s', { sections: names.join(', ') }) : '';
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
