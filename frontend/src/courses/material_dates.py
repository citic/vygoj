""" The dates when the materials of a course open and close, as its pages show them: the ones of a
section, which its calendar finds (courses/section_calendar.py) or its professor sets by hand
(courses/section_deadline.py), or the weeks or days of the plan of the course for its professor, who
sees it without a section, e.g. 'Week 4'. The server writes the
dates in the time zone of the judge, and static/js/material-dates.js in the one of the browser, with
the time left, which it counts from the seconds that the server sends, so a wrong clock in the
computer of the user does not change it. See "Dates of the contents" in design/readme.adoc """
import datetime
import typing

import vyg
from babel.dates import format_skeleton, format_time, get_day_names, get_month_names
from flask_babel import get_locale, gettext

from courses.course_contents import numbered_contents
from courses.course_section import CourseSection
from courses.section_calendar import MaterialDates, SectionCalendar, split_time, time_zone
from courses.section_deadline import SectionDeadline, accepts_deadline

# The deadline of a material is near when it is this close, and the course page highlights it
SOON = datetime.timedelta(days=2)
# A material is open during the last minute that its deadline names
MINUTE = datetime.timedelta(minutes=1)
# Times that the contents of a course may leave out, because people take them for granted: the ones
# of a material that opens at the beginning of a day, and of one that closes at its end
DAY_START, DAY_END = '00:00', '23:59'

class CompactTime(typing.NamedTuple):
    """ A date and time in little room, in parts: the contents of a course leave out the time, and
    then the weekday, while their titles need the room (static/js/course/course.js) """
    # The short name of the weekday, e.g. Sat, the month and day, e.g. Apr-03, and the time from
    # 00:00 to 23:59
    weekday: str
    date: str
    time: str
    # Whether the time always shows, because the day alone would tell another moment (DAY_START
    # and DAY_END), e.g. a deadline at 10:00
    timed: bool

class ShownTime(typing.NamedTuple):
    """ When a material opens or closes, as the pages show it """
    # The date and time, or the week or day of the plan of the course
    text: str
    # The date and time in ISO 8601 with its time zone, and the seconds from now until the material
    # opens or closes, negative after it. None in a plan
    iso: str | None = None
    seconds: int | None = None
    # The date and time for the contents of the course. None in a plan
    compact: CompactTime | None = None

class ShownDates(typing.NamedTuple):
    """ The dates of a material, as the pages show them """
    # None if the material is always open, or never closes
    start: ShownTime | None
    finish: ShownTime | None
    # 'waiting' before the start, 'open', 'soon' when the deadline is near, or 'closed' after it.
    # None in a plan
    state: str | None
    # Whether the contents of the course show the start of the material: until it opens, only where
    # it changes, not in each material of a section that opens then
    shows_start: bool
    # Whether the professor set the deadline of this material by hand, not the one of a section
    # that contains it, and the last minute that it would have without that, in ISO 8601, or None
    # if it would never close
    manual: bool = False
    automatic: str | None = None

class CourseDates:
    """ The dates of the materials of a version of a course in a section, or its plan without a
    section """

    def __init__(self, course: vyg.Course, section: CourseSection | None):
        """ The dates of the given version of the course, the one that the section shows """
        self.time_unit = course.time_unit
        self.planned = section is None
        # None too in a section without start date, whose materials have no dates
        self.calendar = section and SectionCalendar.of_section(section, course)
        # The deadlines that the professor set by hand, also in a section without start date
        self.deadlines = SectionDeadline.of_section(section.id) if section else {}
        # The same moment for every material
        self.now = datetime.datetime.now(datetime.timezone.utc)

    def moments(self, material: vyg.Material) -> MaterialDates:
        """ Return when the material opens and closes in the section """
        start = material.get_start() if self.calendar else None
        return MaterialDates(None if start is None else self.calendar.start(start),
            self.finish(material, self.deadlines.get(material.name)))

    def finish(self, material: vyg.Material,
            deadline: datetime.datetime | None) -> datetime.datetime | None:
        """ Return when the material closes with the given deadline by hand, or without it (None),
        in the time zone of the sections: the nearest date wins, from the one of the material to the
        ones of the sections that contain it, and by hand before the one of the catalog """
        while deadline is None:
            time = material.get_own_finish()
            if self.calendar and time is not None:
                return self.calendar.finish(time)
            material = material.get_parent()
            if material is None:
                return None
            deadline = self.deadlines.get(material.name)
        return deadline.astimezone(time_zone()) + MINUTE

    def accepts_deadline(self, material: vyg.Material) -> bool:
        """ True if the professor may set the deadline of the material by hand """
        return accepts_deadline(material)

    def shown(self, material: vyg.Material) -> ShownDates | None:
        """ Return the dates of the material as the pages show them, or None if it has none """
        if self.planned:
            start, finish, state = self.plan(material.get_start()), self.plan(
                material.get_finish()), None
        else:
            dates = self.moments(material)
            state = self.state(dates)
            start = self.shown_time(dates.start, dates.start, DAY_START)
            finish = self.shown_time(dates.last_minute, dates.finish, DAY_END)
        if start is None and finish is None:
            return None
        parent = material.get_parent()
        changes = parent is None or material.get_start() != parent.get_start()
        shows_start = bool(start and changes and state in (None, 'waiting'))
        if material.name not in self.deadlines:
            return ShownDates(start, finish, state, shows_start)
        automatic = MaterialDates(None, self.finish(material, None)).last_minute
        return ShownDates(start, finish, state, shows_start, manual=True,
            automatic=automatic and automatic.isoformat())

    def has_dates(self, contents: list) -> bool:
        """ True if a material of the contents has a date to show """
        return any(self.shown(material) for _, material in numbered_contents(contents))

    def state(self, dates: MaterialDates) -> str:
        """ Return the state of a material with the given dates now (ShownDates.state) """
        if dates.finish and dates.finish <= self.now:
            return 'closed'
        if dates.start and dates.start > self.now:
            return 'waiting'
        return 'soon' if dates.finish and dates.finish - self.now <= SOON else 'open'

    def plan(self, time: int | str | None) -> ShownTime | None:
        """ Return the time of the catalog of the course as its professor reads it, e.g. 'Week 4'
        for 4, or 'Week 4, Wed' for '4 wed', or None """
        if time is None:
            return None
        unit, weekday = split_time(time)
        if self.time_unit == 'day':
            return ShownTime(gettext('Day %(number)s', number=unit))
        if weekday is None:
            return ShownTime(gettext('Week %(number)s', number=unit))
        return ShownTime(gettext('Week %(number)s, %(weekday)s', number=unit,
            weekday=get_day_names('abbreviated', locale=get_locale())[weekday]))

    def shown_time(self, shown: datetime.datetime | None, moment: datetime.datetime | None,
            usual: str) -> ShownTime | None:
        """ Return the given date and time to show, with the seconds left until the moment, which is
        a minute later for a deadline (MaterialDates.last_minute), or None. usual is the time that
        the contents of the course may leave out """
        if shown is None:
            return None
        return ShownTime(moment_text(shown), shown.isoformat(),
            int((moment - self.now).total_seconds()), compact_time(shown, usual))

def moment_text(moment: datetime.datetime) -> str:
    """ Return the date and time in the language of the page and in its own time zone, as
    material-dates.js writes it, e.g. Sat, Apr 3, 11:59 PM """
    options = { 'tzinfo': moment.tzinfo, 'locale': get_locale() }
    return (f'{format_skeleton("MMMEd", moment, **options)}, '
        f'{format_time(moment, "short", **options)}')

def compact_time(moment: datetime.datetime, usual: str) -> CompactTime:
    """ Return the parts of the date and time in the language of the page and in its own time zone,
    as material-dates.js writes them, e.g. Sat Apr-03 23:59, or Sáb 03-Abr 23:59 in Spanish. The
    usual time may be left out """
    weekday = get_day_names('abbreviated', locale=get_locale())[moment.weekday()]
    month = get_month_names('abbreviated', locale=get_locale())[moment.month]
    return CompactTime(capitalized(weekday), gettext('%(month)s-%(day)s',
        month=capitalized(month), day=f'{moment:%d}'), f'{moment:%H:%M}',
        f'{moment:%H:%M}' != usual)

def capitalized(name: str) -> str:
    """ Return the name of a day or month with its first letter in upper case """
    return name[:1].upper() + name[1:]

class DateChange(typing.NamedTuple):
    """ The dates of a material that change between two versions of a course in a section """
    # The number and title of the material in the course page
    label: str
    old: ShownDates | None
    new: ShownDates | None

def date_changes(old_course: vyg.Course, new_course: vyg.Course, section: CourseSection) -> list:
    """ Return the dates that change for the students of the section from the old version of its
    course to the new one, as DateChange in the order of the new one. A material whose dates change
    as the ones of the section that contains it is not listed: they are the same change. Neither
    are the ones that only one of the versions has """
    old_dates, new_dates = CourseDates(old_course, section), CourseDates(new_course, section)
    # The dates in both versions of each material that both have
    versions = {}
    changes = []
    for number, material in numbered_contents(new_course.contents):
        old_material = old_course.find_symbol(material.name)
        if old_material is None or old_material.type != material.type:
            continue
        dates = old_dates.moments(old_material), new_dates.moments(material)
        versions[material] = dates
        if dates[0] != dates[1] and dates != versions.get(material.get_parent()):
            title = material.title or material.folder or material.name
            changes.append(DateChange(f'{number} {title}', old_dates.shown(old_material),
                new_dates.shown(material)))
    return changes
