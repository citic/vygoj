// The days without lessons of the institutions, as the form of a section needs them: the weeks that
// the estimate of its end date skips, and the holidays that do not move its dates. The server
// counts the same weeks for the dates of the contents (src/courses/section_calendar.py). Days are
// ISO texts (yyyy-mm-dd), which sort as dates

// Most weeks that an estimate looks at, ten years, whatever the breaks have
const MAX_WEEKS = 520;
// Most weeks whose holidays are found, two years, e.g. of a section that ends in 2100
const MAX_HOLIDAY_WEEKS = 104;
// Positions of the days of a week
const WEEK_DAYS = [0, 1, 2, 3, 4, 5, 6];

/**
 * Return the day plus the given number of days
 * @param {string} day
 * @param {number} days
 * @returns {string}
 */
export function addDays(day, days) {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/**
 * Return whether the break has the day. A yearly one has the same days of each year from its
 * first ones on, and may go from a year to the next one
 * @param {{first_day: string, last_day: string, yearly: boolean}} item
 * @param {string} day
 * @returns {boolean}
 */
function hasDay({ first_day: first, last_day: last, yearly }, day) {
  if (!yearly || day < first) {
    return day >= first && day <= last;
  }
  const [from, to, current] = [first, last, day].map((text) => text.slice(5));
  return from <= to ? current >= from && current <= to : current >= from || current <= to;
}

export class LessonCalendar {
  // The calendars that the server sends (form_calendar()), as { first_weekday: number,
  // skipped_week_days: number, holy_week: string, holy_weeks: string[],
  // institutions: { <id>: { skips_holy_week: boolean, breaks: object[] } } }
  data;

  constructor(data) {
    this.data = data;
  }

  /**
   * Return the calendar of the institution, or one without breaks for an empty id
   * @param {string} institution
   * @returns {{skips_holy_week: boolean, breaks: object[]}}
   */
  institution(institution) {
    return this.data.institutions[institution] ?? { skips_holy_week: false, breaks: [] };
  }

  /**
   * Return the first day of the week of the day
   * @param {string} day
   * @returns {string}
   */
  weekStart(day) {
    const weekday = new Date(`${day}T00:00:00Z`).getUTCDay();
    return addDays(day, -((weekday - this.data.first_weekday + 7) % 7));
  }

  /**
   * Return the names of what leaves the week of the given first day without lessons, or an empty
   * list if the week has them
   * @param {string} week
   * @param {string} institution the id of the institution, or an empty text without it
   * @returns {string[]}
   */
  skippedNames(week, institution) {
    const { skips_holy_week: skipsHolyWeek, breaks } = this.institution(institution);
    if (skipsHolyWeek && this.data.holy_weeks.includes(week)) {
      return [this.data.holy_week];
    }
    const found = WEEK_DAYS.map((position) => addDays(week, position))
      .map((day) => breaks.filter((item) => hasDay(item, day)))
      .filter((items) => items.length > 0);
    return found.length >= this.data.skipped_week_days
      ? [...new Set(found.flat().map((item) => item.name))] : [];
  }

  /**
   * Return the last day of the given number of weeks with lessons, counting the week of the start
   * as the first one, and the weeks skipped until then, the consecutive ones of the same breaks
   * together, or null if there are not so many
   * @param {string} start
   * @param {number} weeks
   * @param {string} institution
   * @returns {{end: string, skipped: {first: string, last: string, names: string}[]}|null}
   */
  teach(start, weeks, institution) {
    let week = this.weekStart(start);
    const skipped = [];
    let taught = 0;
    for (let number = 0; number < MAX_WEEKS; number += 1) {
      const names = this.skippedNames(week, institution).join(', ');
      const last = addDays(week, 6);
      const previous = skipped.at(-1);
      if (names === '') {
        taught += 1;
      } else if (previous?.names === names && addDays(previous.last, 1) === week) {
        previous.last = last;
      } else {
        skipped.push({ first: week, last, names });
      }
      if (taught === weeks) {
        return { end: last, skipped };
      }
      week = addDays(week, 7);
    }
    return null;
  }

  /**
   * Return the days between both ones, included, of the weeks that are not skipped, of up to
   * MAX_HOLIDAY_WEEKS weeks
   * @param {string} start
   * @param {string} end
   * @param {string} institution
   * @returns {string[]}
   */
  taughtDays(start, end, institution) {
    const first = this.weekStart(start);
    const days = [];
    for (let number = 0; number < MAX_HOLIDAY_WEEKS; number += 1) {
      const week = addDays(first, 7 * number);
      if (week > end) {
        break;
      }
      if (this.skippedNames(week, institution).length === 0) {
        days.push(...WEEK_DAYS.map((position) => addDays(week, position))
          .filter((day) => day >= start && day <= end));
      }
    }
    return days;
  }

  /**
   * Return the days of the breaks between both days, included, that are not in a skipped week, so
   * they do not move the dates of the section, by their first days
   * @param {string} start
   * @param {string} end
   * @param {string} institution
   * @returns {{name: string, first: string, last: string}[]}
   */
  holidays(start, end, institution) {
    const { breaks } = this.institution(institution);
    const days = breaks.length > 0 ? this.taughtDays(start, end, institution) : [];
    const holidays = [];
    breaks.forEach((item) => {
      let current = null;
      days.filter((day) => hasDay(item, day)).forEach((day) => {
        if (current && addDays(current.last, 1) === day) {
          current.last = day;
        } else {
          current = { name: item.name, first: day, last: day };
          holidays.push(current);
        }
      });
    });
    return holidays.sort((a, b) => a.first.localeCompare(b.first));
  }
}
