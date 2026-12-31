import _ from './i18n.js';
import transposeButton from './transpose-button.js';

// The hours that the schedule has at least, which other lessons extend
const FIRST_HOUR = 7;
const LAST_HOUR = 21;

// Returns the hour of the minutes since midnight, e.g. 9:00, as the schedules of the sections
const timeOf = (minutes) => `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}`;

// Whether two lessons, [day, start, end], are at the same time at some moment
export const overlap = ([day, start, end], [otherDay, otherStart, otherEnd]) => day === otherDay
  && start < otherEnd && otherStart < end;

// The schedule of a week (week_schedule_macros.html), with the days in its rows, or in its columns
// if the user transposes it, and a title that folds it. The browser remembers both. The classes
// that extend it choose its lessons: the schedule of an offer of courses (admin/week-schedule.js),
// and the one of a student (courses/student-schedule.js). A lesson is { time: number[], [day,
// start, end] in minutes since midnight; name, details, kind: string; isClash: boolean, if it is at
// the same time as one that the user chose }
export default class WeekGrid {
  // The part of the page that has the schedule, HTMLElement, and the schedule, which the server may
  // answer again
  section;

  element;

  // The start of the keys of localStorage with whether the user folded the schedule (folded: yes),
  // and where its days are (days: rows, the first ones, or columns)
  key;

  constructor(section, key) {
    this.section = section;
    this.key = key;
  }

  start() {
    this.section.addEventListener('click', ({ target }) => {
      const button = target.closest('.week_schedule :is(.transpose, h4 button)');
      if (button?.matches('.transpose')) {
        this.transpose();
      } else if (button) {
        window.localStorage.setItem(`${this.key}/folded`, button.ariaExpanded === 'true' ? 'yes' : '');
        this.fold();
      }
    });
  }

  // Prepares the schedule that the section has now, for days with the hours of all the given
  // lessons, number[][], so showing others does not move them
  setup(times) {
    this.element = this.section.querySelector('.week_schedule');
    this.element.hidden = false;
    this.setHours(times);
    this.orient();
    this.fold();
  }

  // Shows only the title if the user folded the schedule
  fold() {
    const isFolded = window.localStorage.getItem(`${this.key}/folded`) === 'yes';
    this.element.querySelector('h4 button').setAttribute('aria-expanded', !isFolded);
    this.element.querySelector('.week').hidden = isFolded;
  }

  // Puts the days in the rows or in the columns, as the user chose, with the button that transposes
  // them in the corner
  orient() {
    const inColumns = window.localStorage.getItem(`${this.key}/days`) === 'columns';
    this.element.dataset.days = inColumns ? 'columns' : 'rows';
    this.element.querySelector('.corner').replaceChildren(transposeButton(inColumns
      ? _('Show the days in the rows') : _('Show the days in the columns')));
  }

  // Puts the days in the columns and the hours in the rows, or the other way around, and keeps the
  // focus on the button
  transpose() {
    window.localStorage.setItem(`${this.key}/days`, this.element.dataset.days === 'rows' ? 'columns' : 'rows');
    this.orient();
    this.element.querySelector('.transpose').focus();
  }

  // Gives the days the hours of the lessons
  setHours(times) {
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

  // Shows the lessons, and the names of the sections that would show if they had some, string[]
  showLessons(lessons, unscheduled) {
    this.element.querySelectorAll('.day').forEach((day) => {
      const number = Number(day.dataset.day);
      this.showDay(day, lessons.filter(({ time }) => time[0] === number));
    });
    this.element.querySelector('.unscheduled').textContent = unscheduled.length
      ? _('Without schedule: %(sections)s', { sections: unscheduled.join(', ') }) : '';
  }

  // Shows the lessons in the row or column of a day. Each one takes the first line where no other
  // one is at its time, in the order given, but narrow pages and screen readers read them by their
  // hours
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
    time: [, start, end], name, details, kind, isClash = false,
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

  // Scrolls the page if the schedule, which stays at the bottom of wide windows, covers the element
  uncover(element) {
    const { top } = this.element.getBoundingClientRect();
    window.scrollBy(0, Math.max(element.getBoundingClientRect().bottom - top, 0));
  }
}
