""" The calendar of a section of a course: the dates of its materials. The catalog of a course gives
when each section, problem, and page of its contents opens and closes (start and finish) as time
units of the course, weeks or days, because the course is offered many times. The calendar turns
them into the dates of a section, from its start and end dates:

- The unit 1 is the week (or the day) when the section starts. Weeks are whole, from the weekday of
  the FIRST_WEEKDAY setting. Weeks without lessons are skipped, as if they did not exist: Holy Week
  with the SKIP_HOLY_WEEK setting.
- If the course gives its duration (e.g. 16 weeks), the units planned fill the weeks from the start
  to the end of the section, so a course of 16 weeks fits in a section of 8. Without it, or in a
  section without end date, each unit takes its real time.
- A material opens at the beginning of what its start names, and closes at the end of what its
  finish names, a whole unit or a day of a week, in the time zone of the TIME_ZONE setting. With
  weeks from Sunday, finish: 4 is the Saturday of the week 4 at midnight, and finish: 4 wed its
  Wednesday.

See "Dates of the contents" in design/readme.adoc """

import datetime
import math
import typing
import zoneinfo

import vyg
from flask import current_app as app

from settings import SettingsError

# Weekdays that FIRST_WEEKDAY takes, in the order of datetime.date.weekday()
WEEKDAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
WEEK = datetime.timedelta(weeks=1)
# Days of each time unit of a course (vyg.Course.time_unit)
UNIT_DAYS = { 'week': 7, 'day': 1 }

def check_config(config: dict):
    """ Raise SettingsError if a setting of the calendars in config.py is not valid """
    if not isinstance(config['SKIP_HOLY_WEEK'], bool):
        raise SettingsError('SKIP_HOLY_WEEK in config.py must be True or False')
    if config['FIRST_WEEKDAY'] not in WEEKDAYS:
        raise SettingsError(f'FIRST_WEEKDAY in config.py must be one of {", ".join(WEEKDAYS)}')
    try:
        if config['TIME_ZONE'] != '':
            zoneinfo.ZoneInfo(config['TIME_ZONE'])
    # A name that does not exist, that is not valid, or that is a folder of time zones, e.g.
    # America, or a value that is not a text
    except (KeyError, ValueError, OSError, TypeError, AttributeError) as error:
        raise SettingsError('TIME_ZONE in config.py must be the name of a time zone that this '
            'server has, e.g. "America/Costa_Rica", or empty for the one of the server') from error

def time_zone() -> datetime.tzinfo | None:
    """ Return the time zone of the dates of the sections, or None for the one of the server """
    name = app.config['TIME_ZONE']
    return zoneinfo.ZoneInfo(name) if name else None

def today() -> datetime.date:
    """ Return the current date in the time zone of the sections """
    return datetime.datetime.now(time_zone()).date()

def week_position(weekday: int) -> int:
    """ Return the position in the weeks, 0 for their first day, of the weekday, 0 for Monday """
    return (weekday - WEEKDAYS.index(app.config['FIRST_WEEKDAY'])) % 7

def week_start(day: datetime.date) -> datetime.date:
    """ Return the first day of the week of the given day """
    return day - datetime.timedelta(days=week_position(day.weekday()))

def easter(year: int) -> datetime.date:
    """ Return the Easter Sunday of the year in the Gregorian calendar (the anonymous algorithm of
    Meeus, Jones, and Butcher) """
    golden = year % 19
    century, rest = divmod(year, 100)
    # Days from March 21 to the full moon of Easter, with the corrections of the leap years and of
    # the moon in each century
    moon = (19 * golden + century - century // 4 - (8 * century + 13) // 25 + 15) % 30
    # Days from the full moon to the next Sunday
    sunday = (32 + 2 * (century % 4) + 2 * (rest // 4) - moon - rest % 4) % 7
    late = (golden + 11 * moon + 22 * sunday) // 451
    month, day = divmod(moon + sunday - 7 * late + 114, 31)
    return datetime.date(year, month, day + 1)

def holy_week(year: int) -> datetime.date:
    """ Return the first day of the week of the Good Friday of the year, the days of Holy Week that
    have no lessons, whatever the weekday when weeks start """
    return week_start(easter(year) - datetime.timedelta(days=2))

def skipped_weeks(first_year: int, last_year: int) -> list:
    """ Return the first days of the weeks without lessons of the given years, both included """
    if not app.config['SKIP_HOLY_WEEK']:
        return []
    return [holy_week(year) for year in range(first_year, last_year + 1)]

def form_calendar(first_year: int, last_year: int) -> dict:
    """ Return what the form of a section needs to estimate its end date (section.js): the first
    weekday of the weeks, from 0 (Sunday) to 6, as JavaScript numbers them, and the first days of
    the weeks without lessons of the given years, as ISO texts """
    return { 'first_weekday': (WEEKDAYS.index(app.config['FIRST_WEEKDAY']) + 1) % 7,
        'skipped_weeks': [week.isoformat() for week in skipped_weeks(first_year, last_year)] }

def split_time(time: int | str) -> tuple[int, int | None]:
    """ Return the number of the unit of a time of the catalog, which is checked (parse_courses()),
    and its weekday, 0 for Monday, or None without it, e.g. (4, 2) for '4 wed' """
    unit, _, weekday = str(time).partition(' ')
    return int(unit), [name[:3] for name in WEEKDAYS].index(weekday) if weekday else None

def end_order(time: int | str) -> tuple[int, int]:
    """ Return the key that sorts the times of the catalog by when they end: a whole week, e.g. 4,
    after its weekdays, e.g. '4 wed', which go in the order of the weeks """
    unit, weekday = split_time(time)
    return unit, 7 if weekday is None else week_position(weekday)

class MaterialDates(typing.NamedTuple):
    """ When a material opens and closes to the students of a section, or None if it is always open,
    or never closes. It is open in the half-open interval [start, finish[, so what arrives before
    the finish is on time """
    start: datetime.datetime | None
    finish: datetime.datetime | None

    @property
    def last_minute(self) -> datetime.datetime | None:
        """ The last minute when the material is open, or None if it never closes. People read it
        better than the finish: a material that closes on Sunday at 00:00 is for the Saturday at
        23:59 """
        return self.finish and self.finish - datetime.timedelta(minutes=1)

class SectionCalendar:
    """ The calendar of a section, which gives the dates of the times of its course, e.g. when its
    week 4 ends. CourseDates (courses/material_dates.py) finds the ones of its materials """

    def __init__(self, start_date: datetime.date, end_date: datetime.date | None,
            course: vyg.Course):
        """ The calendar of a section of the course with the given dates, the end date is optional.
        The time unit and the duration of the course are checked (parse_courses()) """
        self.start_date = start_date
        # First day of the week 1, which may be before the start date
        self.first_week = week_start(start_date)
        # Days with lessons that each unit of the course takes
        self.unit_days = UNIT_DAYS[course.time_unit]
        if course.duration and end_date:
            self.unit_days = 7 * self.teaching_weeks(end_date) / course.duration

    @staticmethod
    def of_section(section, course: vyg.Course) -> 'SectionCalendar | None':
        """ Return the calendar of the section (CourseSection) with the given version of its course,
        the one that the section shows, or None if it has no start date, so its materials have no
        dates """
        if section.start_date is None:
            return None
        return SectionCalendar(section.start_date, section.end_date, course)

    def teaching_weeks(self, end_date: datetime.date) -> int:
        """ Return the weeks with lessons from the start to the given end of the section, at least
        one, counting the ones where it starts and ends as whole """
        last_week = week_start(end_date)
        skipped = sum(self.first_week <= week <= last_week
            for week in skipped_weeks(self.first_week.year, last_week.year))
        return max((last_week - self.first_week) // WEEK + 1 - skipped, 1)

    def teaching_day(self, number: int) -> datetime.date:
        """ Return the day of the given number among the days of the weeks with lessons, 0 for the
        first day of the week 1, but never before the start date of the section """
        week = self.first_week + number // 7 * WEEK
        # Each week without lessons from the week 1 moves the next ones, maybe beyond another one
        year = self.first_week.year
        while (skipped := skipped_weeks(year, year)) and skipped[0] <= week:
            if skipped[0] >= self.first_week:
                week += WEEK
            year += 1
        return max(week + datetime.timedelta(days=number % 7), self.start_date)

    def span(self, time: int | str) -> tuple[float, float]:
        """ Return the days with lessons that the time names, as the half-open interval of their
        numbers (teaching_day()): the ones of a unit of the course, e.g. 4, or of a weekday of a
        week, e.g. '4 wed'. They have fractions if the weeks of the section are not as many as the
        ones of the course """
        unit, weekday = split_time(time)
        begin, end = unit - 1, unit
        if weekday is not None:
            begin += week_position(weekday) / 7
            end = begin + 1 / 7
        # Rounded, so the errors of floating point do not move them to other days
        return round(begin * self.unit_days, 6), round(end * self.unit_days, 6)

    def start(self, time: int | str) -> datetime.datetime | None:
        """ Return when a material whose start is the given time opens, the beginning of the first
        day of the time, or None if it is beyond the last year of the calendar """
        begin, _ = self.span(time)
        return self.midnight(math.floor(begin))

    def finish(self, time: int | str) -> datetime.datetime | None:
        """ Return when a material whose finish is the given time closes, the end of the last day
        of the time, which is the beginning of the next one, or None as start() """
        _, end = self.span(time)
        return self.midnight(math.ceil(end) - 1, 1)

    def midnight(self, number: int, days_after: int = 0) -> datetime.datetime | None:
        """ Return the beginning of the day of the given number (teaching_day()), or of the one
        that is some days after it, with lessons or not, with its time zone, or None if it is
        beyond the last year of the calendar, e.g. the unit 1000 of a course planned for 2 in a
        section of years """
        try:
            day = self.teaching_day(number) + datetime.timedelta(days=days_after)
        except (OverflowError, ValueError):
            return None
        moment = datetime.datetime.combine(day, datetime.time.min)
        zone = time_zone()
        return moment.replace(tzinfo=zone) if zone else moment.astimezone()
