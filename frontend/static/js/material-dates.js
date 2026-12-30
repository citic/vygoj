// The dates when the materials of a course open and close (src/courses/material_dates.py, the
// shown_time macro of macros.html), in the contents of the course, the problems, the pages, and the
// update of a section. The server writes them in the time zone of the judge, for the pages without
// scripts, and this module in the one of the browser, with the time left in the problems and pages
// (the time_left elements), and in the titles of the others. The contents of a course have the
// dates and the times left in parts (data-compact), show one of both, and leave out the parts that
// do not fit (course/contents-table.js). site.js sets them up in every page, and
// course/deadline-editor.js the ones that the professor changes
import _ from './i18n.js';

// Format of the dates, as moment_text() of material_dates.py, and the one of their titles
const DATE_FORMAT = {
  weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
};
const FULL_FORMAT = { dateStyle: 'full', timeStyle: 'short' };
// Units of the time left, from the largest, in seconds, with their symbols, which are the same ones
// in every language
const UNITS = [['day', 86400, 'd'], ['hour', 3600, 'h'], ['minute', 60, 'min']];
// Milliseconds between two updates of the time left
const UPDATE_INTERVAL = 30000;
// Times that the contents of a course may leave out, as the ones of material_dates.py: the ones of
// a material that opens at the beginning of a day, and of one that closes at its end
const DAY_START = '00:00';
const DAY_END = '23:59';

// The most seconds left of each level of urgency of a deadline, from the highest one, as
// URGENCY_LEVELS of material_dates.py. A deadline farther than all of them has the level 1, and the
// highest level is the state soon
const URGENCY_LEVELS = [[2 * 86400, 5], [4 * 86400, 4], [7 * 86400, 3], [14 * 86400, 2]];
const SOON = 5;
// Seconds of an hour
const HOUR = 3600;
// The most hours left of a deadline that blinks in the contents of a course (courses.css), faster
// each hour, unless the user passed its material
const BLINK_HOURS = 24;
// Event of the element with the dates of a material (data-state) whose deadline passes while the
// page is open
const CLOSED_EVENT = 'materialclosed';

// When the server sent each date of the page, in milliseconds, WeakMap of HTMLTimeElement to
// number. The seconds that it sent count from then, so the clock of the computer may be wrong
const loaded = new WeakMap();

// Timer that updates the time left, number
let updateTimer;

// The date and time in the language of the page and in the time zone of the browser, as
// moment_text() of material_dates.py, e.g. Sat, Apr 3, 11:59 PM
export function dateText(date) {
  return date.toLocaleString(document.documentElement.lang, DATE_FORMAT);
}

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

// The time until or since a moment in its two largest units, e.g. ['17h', '33min'], ['12d', '4h'],
// or only one if the other is zero, e.g. ['33min'], and a minute at least
function durationParts(seconds) {
  let rest = Math.max(Math.abs(seconds), UNITS.at(-1)[1]);
  const largest = UNITS.findIndex(([, size]) => rest >= size);
  return UNITS.slice(largest, largest + 2).map(([, size, symbol]) => {
    const value = Math.trunc(rest / size);
    rest -= value * size;
    return value > 0 ? `${value}${symbol}` : '';
  }).filter(Boolean);
}

// The message of the time left in the contents of a course, with the place of its duration. The
// materials that closed only tell when, and so does the start of the ones that are not waiting
// anymore (isOpen), e.g. the earlier one of a student, which their professor sees.
// TODO(jhc): the ones that still take late work, 13h 18min overdue (#233)
function timeLeftMessage(seconds, isStart, isOpen) {
  if (isStart) {
    if (seconds > 0) {
      return _('Opens in %(time)s');
    }
    return isOpen ? _('Opened %(time)s ago') : _('Opens now');
  }
  return seconds > 0 ? _('%(time)s left') : _('Closed %(time)s ago');
}

// Writes the time left of a compact date in parts, e.g. 17h 33min left, or Closed 13h 18min ago:
// the words around the duration, and its largest and smallest units. The contents leave out the
// words of the deadlines, and then the smallest unit, as the parts of the dates (data-date-size)
function showCompactLeft(element, seconds) {
  const isOpen = element.closest('[data-state="waiting"]') === null;
  const [before, after] = timeLeftMessage(seconds, element.closest('.start') !== null, isOpen)
    .split('%(time)s');
  if (after === undefined) {
    element.textContent = before;
    return;
  }
  const [largest, smallest] = durationParts(seconds);
  const parts = [['words', before], ['largest', largest],
    ['smallest', smallest && ` ${smallest}`], ['words', after]];
  element.replaceChildren(...parts.filter(([, text]) => text).map(([name, text]) => {
    const part = document.createElement('span');
    part.className = name;
    part.textContent = text;
    return part;
  }));
}

// Colors a material by the seconds left until its deadline, as CourseDates of material_dates.py
// did when it sent the page, so the page follows the time while it is open. The ones that have not
// opened keep their state until the page loads again, as their links
function showUrgency(element, seconds) {
  const { dataset } = element;
  if (seconds > 0 && seconds <= BLINK_HOURS * HOUR) {
    element.style.setProperty('--hours-left', Math.floor(seconds / HOUR));
  } else {
    element.style.removeProperty('--hours-left');
  }
  if (seconds <= 0) {
    delete dataset.urgency;
    if (dataset.state !== 'closed') {
      dataset.state = 'closed';
      element.dispatchEvent(new CustomEvent(CLOSED_EVENT));
    }
    return;
  }
  const urgency = URGENCY_LEVELS.find(([most]) => seconds <= most)?.[1] ?? 1;
  dataset.urgency = String(urgency);
  if (dataset.state !== 'waiting') {
    dataset.state = urgency === SOON ? 'soon' : 'open';
  }
}

// Writes the time left of each date of the page that shows it, and colors the deadlines by it. In
// the contents of a course, the date and its time left have both in their titles
function showTimeLeft() {
  document.querySelectorAll('time[data-full]').forEach((time) => {
    const elapsed = (Date.now() - loaded.get(time)) / 1000;
    const seconds = Number(time.dataset.seconds) - elapsed;
    const material = time.closest('.finish')?.closest('[data-state]');
    if (material) {
      showUrgency(material, seconds);
    }
    const left = time.parentElement.querySelector('.time_left');
    const isCompact = 'compact' in time.dataset;
    if (left && !isCompact) {
      left.textContent = `(${relativeTime(seconds)})`;
      return;
    }
    time.title = `${time.dataset.full} (${relativeTime(seconds)})`;
    if (left) {
      left.title = time.title;
      showCompactLeft(left, seconds);
    }
  });
}

// Shows the notice of a problem or page whose deadline passed (closed_notice of macros.html), and
// calls the function that leaves it to be read only, now or when the deadline passes while the
// page is open: its own one (material_dates of macros.html), not the one of another exercise in the
// menu of deadlines of the header. Only the pages whose deadline stops the user have the notice,
// not the review of a student
export function whenClosed(close) {
  const notice = document.getElementById('closed_notice');
  if (!notice) {
    return;
  }
  const show = () => {
    notice.hidden = false;
    close();
  };
  const dates = document.querySelector('.material_dates');
  if (!notice.hidden || dates?.dataset.state === 'closed') {
    show();
  } else {
    dates?.addEventListener(CLOSED_EVENT, show, { once: true });
  }
}

// Writes the dates of the elements of the page that the server has just sent
export function setupMaterialDates(roots = [document]) {
  const times = roots.flatMap((root) => [...root.querySelectorAll('time[data-seconds]')]);
  if (times.length === 0) {
    return;
  }
  const { lang } = document.documentElement;
  times.forEach((time) => {
    const date = new Date(time.dateTime);
    if ('compact' in time.dataset) {
      showCompact(time, date);
    } else {
      time.textContent = dateText(date);
    }
    time.dataset.full = date.toLocaleString(lang, FULL_FORMAT);
    loaded.set(time, Date.now());
  });
  showTimeLeft();
  updateTimer ??= window.setInterval(showTimeLeft, UPDATE_INTERVAL);
}
