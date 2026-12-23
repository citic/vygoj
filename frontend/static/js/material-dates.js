// The dates when the materials of a course open and close (src/courses/material_dates.py, the
// shown_time macro of macros.html), in the contents of the course, the problems, the pages, and the
// update of a section. The server writes them in the time zone of the judge, for the pages without
// scripts, and this module in the one of the browser, with the time left in the problems and pages
// (the time_left elements), and in the titles of the others. The contents of a course have them
// in parts (data-compact), and leave out the ones that do not fit (course/course.js). site.js sets
// them up in every page, and course/deadline-editor.js the ones that the professor changes
import _ from './i18n.js';

// Format of the dates, as moment_text() of material_dates.py, and the one of their titles
const DATE_FORMAT = {
  weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
};
const FULL_FORMAT = { dateStyle: 'full', timeStyle: 'short' };
// Units of the time left, from the largest, in seconds
const UNITS = [['day', 86400], ['hour', 3600], ['minute', 60]];
// Milliseconds between two updates of the time left
const UPDATE_INTERVAL = 30000;
// Times that the contents of a course may leave out, as the ones of material_dates.py: the ones of
// a material that opens at the beginning of a day, and of one that closes at its end
const DAY_START = '00:00';
const DAY_END = '23:59';

// When the server sent each date of the page, in milliseconds, WeakMap of HTMLTimeElement to
// number. The seconds that it sent count from then, so the clock of the computer may be wrong
const loaded = new WeakMap();

// Timer that updates the time left, number
let updateTimer;

// The parts of a compact date, as compact_time() of material_dates.py, e.g. Sat, Apr-03, and 23:59,
// or Sáb, 03-Abr, and 23:59 in Spanish
export function compactParts(date) {
  const part = (options) => {
    const text = date.toLocaleString(document.documentElement.lang, options);
    return text.charAt(0).toUpperCase() + text.slice(1);
  };
  return {
    weekday: part({ weekday: 'short' }),
    date: _('%(month)s-%(day)s', {
      month: part({ month: 'short' }), day: String(date.getDate()).padStart(2, '0'),
    }),
    time: part({ hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }),
  };
}

// Writes the date in the parts of a compact one. Its time always shows if the day alone would tell
// another moment (data-timed), which depends on the time zone of the browser too
function showCompact(element, date) {
  const parts = compactParts(date);
  Object.entries(parts).forEach(([name, text]) => {
    element.querySelector(`.${name}`).textContent = text;
  });
  element.querySelector('.time').toggleAttribute(
    'data-timed',
    parts.time !== (element.closest('.start') ? DAY_START : DAY_END),
  );
}

// The time from now to a moment that is some seconds away, or that passed if they are negative,
// e.g. in 47 hours, or 3 days ago. It takes the largest unit with two of them at least, and never
// tells more time than what is left
export function relativeTime(seconds) {
  const left = Math.abs(seconds);
  const [unit, size] = UNITS.find(([, unitSize]) => left >= 2 * unitSize) ?? UNITS.at(-1);
  const value = Math.max(Math.trunc(left / size), 1) * (seconds < 0 ? -1 : 1);
  return new Intl.RelativeTimeFormat(document.documentElement.lang).format(value, unit);
}

// Writes the time left of each date of the page that shows it
function showTimeLeft() {
  document.querySelectorAll('time[data-full]').forEach((time) => {
    const elapsed = (Date.now() - loaded.get(time)) / 1000;
    const seconds = Number(time.dataset.seconds) - elapsed;
    const left = time.parentElement.querySelector('.time_left');
    if (left) {
      left.textContent = `(${relativeTime(seconds)})`;
    } else {
      time.title = `${time.dataset.full} (${relativeTime(seconds)})`;
    }
  });
}

// Writes the dates of an element of the page that the server has just sent
export function setupMaterialDates(root = document) {
  const times = [...root.querySelectorAll('time[data-seconds]')];
  if (times.length === 0) {
    return;
  }
  const { lang } = document.documentElement;
  times.forEach((time) => {
    const date = new Date(time.dateTime);
    if ('compact' in time.dataset) {
      showCompact(time, date);
    } else {
      time.textContent = date.toLocaleString(lang, DATE_FORMAT);
    }
    time.dataset.full = date.toLocaleString(lang, FULL_FORMAT);
    loaded.set(time, Date.now());
  });
  showTimeLeft();
  updateTimer ??= window.setInterval(showTimeLeft, UPDATE_INTERVAL);
}
