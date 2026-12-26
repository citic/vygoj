""" The calendar of a section of a course: the dates of its materials. The catalog of a course gives
when each section, problem, and page of its contents opens and closes (start and finish) as time
units of the course, weeks or days, because the course is offered many times. The calendar turns
them into the dates of a section, from its start and end dates:

- The unit 1 is the week (or the day) when the section starts. Weeks are whole, from the weekday of
  the FIRST_WEEKDAY setting. The weeks where the institution of the section has no lessons, or in at
  most two of their days, are skipped, as if they did not exist (units/institution_calendar.py).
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
from flask_babel import gettext

from settings import SettingsError
from units.institution_calendar import InstitutionCalendar, institution_calendars

# Weekdays that FIRST_WEEKDAY takes, in the order of datetime.date.weekday()
WEEKDAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
WEEK = datetime.timedelta(weeks=1)
# Days without lessons that make a week be skipped, the working days of a week: single holidays do
# not move the dates of a section
SKIPPED_WEEK_DAYS = 5
# Last year when the weeks of the sections are counted, long after the last date of a section
# (MAX_YEAR in courses/course_section.py). The dates beyond it are no dates
LAST_YEAR = 2200
# Days of each time unit of a course (vyg.Course.time_unit)
UNIT_DAYS = { 'week': 7, 'day': 1 }

def check_config(config: dict):
    """ Raise SettingsError if a setting of the calendars in config.py is not valid """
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

def in_time_zone(moment: datetime.datetime) -> datetime.datetime:
    """ Return the date and time without time zone as one in the time zone of the sections """
    zone = time_zone()
    return moment.replace(tzinfo=zone) if zone else moment.astimezone()

def add_days(moment: datetime.datetime, days: int) -> datetime.datetime:
    """ Return the same time of the day some days after the moment, or before it if they are
    negative, in the time zone of the sections, also when its clocks change between both """
    return in_time_zone(moment.astimezone(time_zone()).replace(tzinfo=None)
        + datetime.timedelta(days=days))

def today() -> datetime.date:
    """ Return the current date in the time zone of the sections """
    return datetime.datetime.now(time_zone()).date()

def local_date(moment: datetime.datetime) -> datetime.date:
    """ Return the date of the moment in the time zone of the sections """
    return moment.astimezone(time_zone()).date()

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

def next_holy_week() -> tuple[datetime.date, datetime.date]:
    """ Return the first and last days of the next Holy Week, or of the current one """
    day = today()
    week = next(week for week in map(holy_week, (day.year, day.year + 1)) if week + WEEK > day)
    return week, week + datetime.timedelta(days=6)

def is_skipped(week: datetime.date, institution: InstitutionCalendar) -> bool:
    """ Return whether the sections of an institution with the given calendar skip the week of the
    given first day: Holy Week if the institution has no lessons then, or a week with at least
    SKIPPED_WEEK_DAYS days in its breaks """
    if institution.skips_holy_week and week == holy_week(week.year):
        return True
    return sum(institution.is_free(week + datetime.timedelta(days=number))
        for number in range(7)) >= SKIPPED_WEEK_DAYS

def form_calendar(first_year: int, last_year: int) -> dict:
    """ Return what the form of a section needs to estimate its end date and to tell its days
    without lessons (static/js/section/lesson-calendar.js, which skips the same weeks): the first
    weekday of the weeks, from 0 (Sunday) to 6, as JavaScript numbers them, the days that make a
    week be skipped, the name of Holy Week and its first days in the given years, as ISO texts, and
    the calendar of each institution, by its id """
    return { 'first_weekday': (WEEKDAYS.index(app.config['FIRST_WEEKDAY']) + 1) % 7,
        'skipped_week_days': SKIPPED_WEEK_DAYS,
        'holy_week': gettext('Holy Week'),
        'holy_weeks': [holy_week(year).isoformat() for year in range(first_year, last_year + 1)],
        'institutions': { institution_id: institution.values()
            for institution_id, institution in institution_calendars().items() } }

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
            course: vyg.Course, institution: InstitutionCalendar = None):
        """ The calendar of a section of the course with the given dates, the end date is optional,
        and the calendar of its institution, without breaks by default. The time unit and the
        duration of the course are checked (parse_courses()) """
        self.start_date = start_date
        self.institution = institution or InstitutionCalendar()
        # First day of the week 1, which may be before the start date
        self.first_week = week_start(start_date)
        # First days of the weeks with lessons found, and of the next week to look at
        # (teaching_week())
        self.weeks = []
        self.next_week = self.first_week
        # Days with lessons that each unit of the course takes
        self.unit_days = UNIT_DAYS[course.time_unit]
        if course.duration and end_date:
            self.unit_days = 7 * self.teaching_weeks(end_date) / course.duration

    @staticmethod
    def of_section(section, course: vyg.Course, institution: InstitutionCalendar = None) \
            -> 'SectionCalendar | None':
        """ Return the calendar of the section (CourseSection) with the given version of its course,
        the one that the section shows, and the given calendar of its institution, the stored one
        by default, or None if it has no start date, so its materials have no dates """
        if section.start_date is None:
            return None
        return SectionCalendar(section.start_date, section.end_date, course,
            institution or InstitutionCalendar.of_unit(section.institution))

    def teaching_weeks(self, end_date: datetime.date) -> int:
        """ Return the weeks with lessons from the start to the given end of the section, at least
        one, counting the ones where it starts and ends as whole """
        weeks = (week_start(end_date) - self.first_week) // WEEK + 1
        return max(sum(not is_skipped(self.first_week + number * WEEK, self.institution)
            for number in range(weeks)), 1)

    def teaching_week(self, number: int) -> datetime.date | None:
        """ Return the first day of the week of the given number among the ones with lessons, 0 for
        the first one, or None if it is after LAST_YEAR. The weeks found are kept, because the
        materials of a course ask for the same ones """
        while len(self.weeks) <= number:
            if self.next_week.year > LAST_YEAR:
                return None
            if not is_skipped(self.next_week, self.institution):
                self.weeks.append(self.next_week)
            self.next_week += WEEK
        return self.weeks[number]

    def teaching_day(self, number: int) -> datetime.date | None:
        """ Return the day of the given number among the days of the weeks with lessons, 0 for the
        first day of the week 1, but never before the start date of the section, or None if it is
        after LAST_YEAR """
        week = self.teaching_week(number // 7)
        return week and max(week + datetime.timedelta(days=number % 7), self.start_date)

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
        day = self.teaching_day(number)
        if day is None:
            return None
        return in_time_zone(datetime.datetime.combine(
            day + datetime.timedelta(days=days_after), datetime.time.min))
