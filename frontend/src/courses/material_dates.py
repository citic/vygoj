""" The dates when the materials of a course open and close, as its pages show them: the ones of a
section, which its calendar finds (courses/section_calendar.py) or its professor sets by hand
(courses/section_deadline.py), or the weeks or days of the plan of the course for its professor, who
sees it without a section, e.g. 'Week 4'. The server writes the
dates in the time zone of the judge, and static/js/material-dates.js in the one of the browser, with
the time left, which it counts from the seconds that the server sends, so a wrong clock in the
computer of the user does not change it. See "Dates of the contents" in design/readme.adoc """
import copy
import datetime
import functools
import typing

import vyg
from babel.dates import format_skeleton, format_time, get_day_names, get_month_names
from flask_babel import get_locale, gettext

from courses.course_contents import list_materials, numbered_contents
from courses.course_section import CourseSection
from courses.material_points import course_values
from courses.section_calendar import (MaterialDates, SectionCalendar, end_order, split_time,
    time_zone)
from courses.section_deadline import SectionDeadline, accepts_deadline
from units.institution_calendar import InstitutionCalendar

# The deadline of a material is near when it is this close, and the course page highlights it
SOON = datetime.timedelta(days=2)
# The most time left of each level of urgency of a deadline, from the highest one, which the pages
# color from red to green. A deadline farther than all of them has the level 1. The same ones
# are in static/js/material-dates.js
URGENCY_LEVELS = ((SOON, 5), (datetime.timedelta(days=4), 4), (datetime.timedelta(days=7), 3),
    (datetime.timedelta(days=14), 2))
# A material is open during the last minute that its deadline names
MINUTE = datetime.timedelta(minutes=1)
# Times that the contents of a course may leave out, because people take them for granted: the ones
# of a material that opens at the beginning of a day, and of one that closes at its end
DAY_START, DAY_END = '00:00', '23:59'

class CompactTime(typing.NamedTuple):
    """ A date and time in little room, in parts: the contents of a course leave out the time, and
    then the weekday, while their titles need the room (static/js/course/contents-table.js) """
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
    # How close the deadline is, from 1, far, to 5, near ('soon'), or None in a plan, without a
    # deadline, or after it
    urgency: int | None
    # Whether the contents of the course show the start of the material: until it opens, only where
    # it changes, not in each material of a section that opens then
    shows_start: bool
    # Whether the professor set a date of this material by hand, not of a section that contains it,
    # and its last minute without them, in ISO 8601, or None if it would never close
    manual: bool = False
    automatic: str | None = None
    # Its last minute without the dates by hand of what is inside it either, where a section goes
    # back when the deadlines that shifted with it shift back too (courses/deadline_shift.py)
    restored: str | None = None

class CourseDates:
    """ The dates of the materials of a version of a course in a section, or its plan without a
    section """

    def __init__(self, course: vyg.Course, section: CourseSection | None,
            now: datetime.datetime = None, institution: InstitutionCalendar = None):
        """ The dates of the given version of the course, the one that the section shows, at the
        moment now (this one by default), e.g. the arrival of a request, with the given calendar
        of its institution (the stored one by default) """
        self.course = course
        self.planned = section is None
        # None too in a section without start date, whose materials have no dates
        self.calendar = section and SectionCalendar.of_section(section, course, institution)
        # The dates that the professor set by hand, also in a section without start date: when the
        # materials open, and their deadlines
        self.starts, self.deadlines = (SectionDeadline.of_section(section.id) if section
            else ({}, {}))
        # The same moment for every material
        self.now = now or datetime.datetime.now(datetime.timezone.utc)

    def copy(self) -> 'CourseDates':
        """ Return the same dates at the same moment, whose dates by hand may change apart """
        other = copy.copy(self)
        other.starts, other.deadlines = dict(self.starts), dict(self.deadlines)
        return other

    @functools.cached_property
    def values(self) -> dict:
        """ The values of the problems and pages of the course, {name: MaterialValue}, found only if
        a page shows the deadline of a section of the contents """
        return course_values(self.course,
            [material for _, material in list_materials(self.course.contents)])

    def moments(self, material: vyg.Material) -> MaterialDates:
        """ Return when the material opens and closes in the section """
        return self.given_moments(material)._replace(finish=self.finish(material, self.deadlines))

    def given_moments(self, material: vyg.Material) -> MaterialDates:
        """ Return when the materials inside the given one that have no dates of their own open and
        close, or the material itself if it is a problem or page """
        return MaterialDates(self.nearest_start(material, self.starts),
            self.nearest_finish(material, self.deadlines))

    def finish(self, material: vyg.Material, deadlines: dict) -> datetime.datetime | None:
        """ Return when the material closes with the given deadlines by hand ({name: last minute}),
        in the time zone of the sections. A section of the contents closes with the last of its
        activities, unless it has a deadline by hand """
        if material.type == 'section' and material.name not in deadlines:
            return self.last_finish(material, lambda item: self.nearest_finish(item, deadlines))
        return self.nearest_finish(material, deadlines)

    def nearest_start(self, material: vyg.Material, starts: dict) -> datetime.datetime | None:
        """ Return the nearest date to the material when something opens, with the given ones by
        hand ({name: start}), as nearest_finish() """
        while material is not None:
            start, time = starts.get(material.name), material.get_own_start()
            if start is not None:
                return start.astimezone(time_zone())
            if self.calendar and time is not None:
                return self.calendar.start(time)
            material = material.get_parent()
        return None

    def nearest_finish(self, material: vyg.Material, deadlines: dict) -> datetime.datetime | None:
        """ Return the nearest date to the material when something closes, from its own to the ones
        of the sections that contain it, and by hand before the one of the catalog, or None """
        while material is not None:
            deadline, time = deadlines.get(material.name), material.get_own_finish()
            if deadline is not None:
                return deadline.astimezone(time_zone()) + MINUTE
            if self.calendar and time is not None:
                return self.calendar.finish(time)
            material = material.get_parent()
        return None

    def last_finish(self, section: vyg.Material, finish_of: typing.Callable,
            order: typing.Callable = None):
        """ Return the last finish of the activities of the section of the contents, by the function
        that finds the one of each material and the key that sorts them, or None if one of them
        never closes. A section without activities has its own """
        finishes = [finish_of(item) for item in self.activities(section)] or [finish_of(section)]
        return None if None in finishes else max(finishes, key=order)

    def activities(self, section: vyg.Material) -> list:
        """ Return the exercises of the section of the contents, its problems and its pages with
        questions, or its other pages if it has none, without the drafts, which students do not
        see """
        materials = [material for _, material in list_materials(section.contents)
            if not self.values[material.name].draft]
        return [material for material in materials if material.type == 'problem'
            or self.values[material.name].points > 0] or materials

    def accepts_deadline(self, material: vyg.Material) -> bool:
        """ True if the professor may set the deadline of the material by hand """
        return accepts_deadline(material)

    def shown(self, material: vyg.Material) -> ShownDates | None:
        """ Return the dates of the material as the pages show them, or None if it has none """
        parent = material.get_parent()
        if self.planned:
            time = (self.last_finish(material, vyg.Material.get_finish, end_order)
                if material.type == 'section' else material.get_finish())
            start, finish = self.plan(material.get_start()), self.plan(time)
            state = urgency = None
            changes = parent is None or material.get_start() != parent.get_start()
        else:
            dates = self.moments(material)
            changes = dates.start != self.nearest_start(parent, self.starts)
            state, urgency = self.state(dates), self.urgency(dates)
            start = self.shown_time(dates.start, dates.start, DAY_START)
            finish = self.shown_time(dates.last_minute, dates.finish, DAY_END)
        if start is None and finish is None:
            return None
        shows_start = bool(start and changes and state in (None, 'waiting'))
        if material.name not in self.deadlines and material.name not in self.starts:
            return ShownDates(start, finish, state, urgency, shows_start)
        others = { name: deadline for name, deadline in self.deadlines.items()
            if name != material.name }
        automatic, restored = (MaterialDates(None, moment).last_minute for moment in (
            self.finish(material, others), self.restored_finish(material)))
        return ShownDates(start, finish, state, urgency, shows_start, manual=True,
            automatic=automatic and automatic.isoformat(),
            restored=restored and restored.isoformat())

    def restored_finish(self, material: vyg.Material) -> datetime.datetime | None:
        """ Return when the material would close without its deadline by hand nor the ones of what
        is inside it (ShownDates.restored) """
        names = { material.name, *(item.name for _, item in numbered_contents(material.contents)) }
        return self.finish(material, { name: deadline for name, deadline in self.deadlines.items()
            if name not in names })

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

    def urgency(self, dates: MaterialDates) -> int | None:
        """ Return how close the deadline of a material with the given dates is now
        (ShownDates.urgency) """
        if dates.finish is None or dates.finish <= self.now:
            return None
        left = dates.finish - self.now
        return next((level for most, level in URGENCY_LEVELS if left <= most), 1)

    def access(self, material: vyg.Material) -> str:
        """ Return what the students of the section may do with the material now: 'solve' it, only
        'read' it after its deadline, or 'none' of them before it opens, or after its deadline if
        its overdue_policy is hidden. TODO(jhc): half of the points after the deadline
        (overdue_policy half, #233), which closes as disabled meanwhile """
        state = self.state(self.moments(material))
        if state == 'closed':
            return 'none' if material.get_overdue_policy() == 'hidden' else 'read'
        return 'none' if state == 'waiting' else 'solve'

    def plan(self, time: int | str | None) -> ShownTime | None:
        """ Return the time of the catalog of the course as its professor reads it, e.g. 'Week 4'
        for 4, or 'Week 4, Wed' for '4 wed', or None """
        if time is None:
            return None
        unit, weekday = split_time(time)
        if self.course.time_unit == 'day':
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

def material_label(number: str, material: vyg.Material) -> str:
    """ Return the number and title of the material in the course page """
    return f'{number} {material.title or material.folder or material.name}'

class DateChange(typing.NamedTuple):
    """ The dates of a material of a section that change, with another version of its course or
    another calendar of its institution """
    # material_label()
    label: str
    old: ShownDates | None
    new: ShownDates | None

def date_changes(old_dates: CourseDates, new_dates: CourseDates) -> list:
    """ Return the dates that change for the students of a section, from its old dates to the new
    ones, of another version of its course or calendar of its institution, as DateChange in the
    order of the new version. A material whose dates change as the ones of the section that
    contains it is not listed: they are the same change. Neither is a section that changes only
    because it follows its last activity, which is listed, nor the materials that only one of the
    versions has """
    # The dates in both versions that each section whose change is listed gives to its materials
    listed = {}
    changes = []
    for number, material in numbered_contents(new_dates.course.contents):
        old_material = old_dates.course.find_symbol(material.name)
        if old_material is None or old_material.type != material.type:
            continue
        given = old_dates.given_moments(old_material), new_dates.given_moments(material)
        if (given[0] == given[1]
                or old_dates.moments(old_material) == new_dates.moments(material)):
            continue
        listed[material] = given
        if given != listed.get(material.get_parent()):
            changes.append(DateChange(material_label(number, material),
                old_dates.shown(old_material), new_dates.shown(material)))
    return changes
