""" The dates when the materials of a course open and close, as its pages show them: the ones of a
section (courses/date_rules.py), or the weeks or days of the plan of the course for its professor,
who sees it without a section, e.g. 'Week 4'. The ones of a student with extensions are in
courses/student_dates.py. The server writes the dates in the time zone of the judge, and
static/js/material-dates.js in the one of the browser, with the time left, which it counts from the
seconds that the server sends, so a wrong clock in the computer of the user does not change it. See
"Dates of the contents" in design/readme.adoc """
import datetime
import typing

import vyg
from babel.dates import format_skeleton, format_time, get_day_names, get_month_names
from flask_babel import get_locale, gettext

from courses.course_contents import list_materials, numbered_contents
from courses.date_rules import MINUTE, DateRules, without
from courses.section_calendar import MaterialDates, end_order, split_time

# The deadline of a material is near when it is this close, and the course page highlights it
SOON = datetime.timedelta(days=2)
# The most time left of each level of urgency of a deadline, from the highest one, which the pages
# color from red to green. A deadline farther than all of them has the level 1. The same ones
# are in static/js/material-dates.js
URGENCY_LEVELS = ((SOON, 5), (datetime.timedelta(days=4), 4), (datetime.timedelta(days=7), 3),
    (datetime.timedelta(days=14), 2))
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
    # Whether the professor set the start or the deadline of this material by hand, not the ones of
    # a section that contains it, and its start and its last minute without them, in ISO 8601, or
    # None if it would always be open, or never close
    manual_start: bool = False
    automatic_start: str | None = None
    manual_deadline: bool = False
    automatic: str | None = None
    # Its last minute without the dates by hand of what is inside it either, where a section goes
    # back when the deadlines that shifted with it shift back too (courses/deadline_shift.py)
    restored: str | None = None
    # Its last minute for the section, in the dates of a student, whose deadline is never before it
    # (courses/student_dates.py), or None if it never closes, or in the dates of the section
    least: str | None = None
    # Whether the professor may change the start of the material (CourseDates.may_change_start()),
    # and whether its deadline by hand changed the day without it, so they should review both
    may_change_start: bool = False
    keeps_start: bool = False

    @property
    def manual(self) -> bool:
        """ True if the pages mark the dates of the material as set by hand """
        return self.manual_start or self.manual_deadline

class CourseDates(DateRules):
    """ The dates of the materials of a version of a course in a section, or its plan without a
    section, as the pages show them """

    def has_manual_start(self, material: vyg.Material) -> bool:
        """ True if the pages mark the start of the material as set by hand """
        return material.name in self.starts

    def has_manual_deadline(self, material: vyg.Material) -> bool:
        """ True if the pages mark the deadline of the material as set by hand """
        return material.name in self.deadlines

    def automatic_start(self, material: vyg.Material) -> datetime.datetime | None:
        """ Return when the material would open without its start by hand """
        return self.nearest_start(material, without(self.starts, material.name))

    def restored_finish(self, material: vyg.Material) -> datetime.datetime | None:
        """ Return when the material would close without its deadline by hand nor the ones of what
        is inside it (ShownDates.restored) """
        return self.finish(material, without(self.deadlines, material.name,
            *(item.name for _, item in numbered_contents(material.contents))))

    def may_change_start(self, material: vyg.Material) -> bool:
        """ True if the professor may change when the material opens: it has not opened, or it would
        not have without its start by hand, so they may take that one back """
        return any(start is not None and start > self.now for start in (
            self.nearest_start(material, self.starts), self.automatic_start(material)))

    def keeps_start(self, material: vyg.Material) -> bool:
        """ True if the professor changed the day of the deadline of the material by hand, but not
        its start, which is its own and has not passed, e.g. of an exam of one day, which would be
        open several. The original deadline is the one without any by hand: the automatic one of a
        section of the contents changes with the ones inside it """
        start = self.nearest_start(material, self.starts)
        if (material.name not in self.deadlines or material.name in self.starts
                or not self.sets_start(material) or start is None or start <= self.now):
            return False
        original = self.finish(material, {})
        return (original is not None and (original - MINUTE).date()
            != self.moments(material).last_minute.date())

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
        shown = ShownDates(start, finish, state, urgency,
            shows_start=bool(start and changes and state in (None, 'waiting')),
            least=last_minute_text(self.least_finish(material)),
            may_change_start=self.may_change_start(material),
            keeps_start=self.keeps_start(material))
        if self.has_manual_start(material):
            automatic = self.automatic_start(material)
            shown = shown._replace(manual_start=True,
                automatic_start=automatic and automatic.isoformat())
        if self.has_manual_deadline(material):
            shown = shown._replace(manual_deadline=True,
                automatic=last_minute_text(self.finish(material,
                    without(self.deadlines, material.name))),
                restored=last_minute_text(self.restored_finish(material)))
        return shown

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

def last_minute_text(finish: datetime.datetime | None) -> str | None:
    """ Return the last minute of a material that closes at the finish, in ISO 8601, or None """
    return finish and MaterialDates(None, finish).last_minute.isoformat()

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

class AccessChanges(typing.NamedTuple):
    """ The problems and pages of a section that other dates open or close now for its students, as
    their labels (material_label()) """
    # The ones already closed that open again, now or later
    reopened: list
    # The ones that close, or that are open now and would wait for a later start
    closed: list

def access_changes(old_dates: CourseDates, new_dates: CourseDates) -> AccessChanges:
    """ Return the problems and pages that change for the students of a section now, from its old
    dates to the new ones, both of the same version of its course at the same moment """
    changes = AccessChanges([], [])
    for number, material in list_materials(new_dates.course.contents):
        old, new = (dates.state(dates.moments(material)) for dates in (old_dates, new_dates))
        if old == 'closed' and new != 'closed':
            changes.reopened.append(material_label(number, material))
        elif old not in ('closed', new) and new in ('closed', 'waiting'):
            changes.closed.append(material_label(number, material))
    return changes

class DateChange(typing.NamedTuple):
    """ The dates of a material of a section that change, with another version of its course,
    another calendar of its institution, or other dates of the section """
    # material_label()
    label: str
    old: ShownDates | None
    new: ShownDates | None

def date_changes(old_dates: CourseDates, new_dates: CourseDates) -> list:
    """ Return the dates that change for the students of a section, from its old dates to the new
    ones, of another version of its course, calendar of its institution, or start and end of the
    section, as DateChange in the order of the new version. A material whose dates change as the
    ones of the section that contains it is not listed: they are the same change, unless that
    section shows other dates, the ones of its last activity. Neither is a section that changes only
    because it follows its last activity, which is listed, nor the materials that only one of the
    versions has """
    # The dates in both versions that each section gives to its materials, if a listed change tells
    # them
    listed = {}
    changes = []
    for number, material in numbered_contents(new_dates.course.contents):
        old_material = old_dates.course.find_symbol(material.name)
        if old_material is None or old_material.type != material.type:
            continue
        given = old_dates.given_moments(old_material), new_dates.given_moments(material)
        moments = old_dates.moments(old_material), new_dates.moments(material)
        if given[0] == given[1] or moments[0] == moments[1]:
            continue
        if given == listed.get(material.get_parent()):
            listed[material] = given
        else:
            listed[material] = given if given == moments else None
            changes.append(DateChange(material_label(number, material),
                old_dates.shown(old_material), new_dates.shown(material)))
    return changes
