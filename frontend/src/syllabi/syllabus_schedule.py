""" The schedule of the letter to the students of a section (cronograma): what happens in each week
of its calendar (courses/section_calendar.py): the contents that open, the exercises that close,
the assessment tasks (courses/task_dates.py), and the days without lessons. See "Letters to the
students" in design/readme.adoc """
import dataclasses
import datetime

import vyg
from babel.dates import format_skeleton
from flask_babel import get_locale, gettext

from courses.course_contents import enabled_contents, list_materials
from courses.course_section import CourseSection
from courses.material_dates import DAY_END, DAY_START, CourseDates, material_label
from courses.material_points import drafts_of
from courses.section_breakdown import section_scheme
from courses.section_calendar import WEEK, holy_week, is_skipped, week_start
from courses.task_dates import TaskDates, TaskTimes
from units.institution_calendar import InstitutionCalendar

# Most weeks of a schedule that also has the ones where nothing happens. A longer section, e.g. an
# indefinite one, only has the others
MAX_WEEKS = 60

@dataclasses.dataclass
class ScheduleEntry:
    """ Something that happens at a moment of the schedule """
    moment: datetime.datetime
    # What opens or closes, e.g. 2.1 Loops
    text: str
    # The time of the day that is usual for it, which the schedule does not tell
    usual: str
    # When it ends in the same day, e.g. an exam, or None
    until: datetime.datetime | None = None

    @property
    def has_time(self) -> bool:
        """ Whether the day alone would tell another moment """
        return self.until is not None or f'{self.moment:%H:%M}' != self.usual

    def day(self) -> str:
        """ Return its day in the language of the user, with its time if it has it, e.g. Wed, Apr 7,
        Wed, Apr 7 10:00, or Wed, Apr 7 10:00-11:50 """
        day = format_skeleton('MMMEd', self.moment.date(), locale=get_locale())
        end = f'-{self.until:%H:%M}' if self.until else ''
        return f'{day} {self.moment:%H:%M}{end}' if self.has_time else day

@dataclasses.dataclass
class ScheduleWeek:
    """ A week of the schedule """
    # Its number among the ones with lessons, from 1, or None without them, or if the section has no
    # start date
    number: int | None
    first_day: datetime.date
    # The names of the days without lessons of the institution in it
    breaks: list
    # Whether the sections skip it, because few days with lessons are left
    is_free: bool
    # What starts in the week, and what ends in it, ScheduleEntry[], in order
    starts: list
    ends: list

    @property
    def last_day(self) -> datetime.date:
        """ Its last day """
        return self.first_day + WEEK - datetime.timedelta(days=1)

    def dates(self) -> str:
        """ Return its first and last days in the language of the user, e.g. Mar 8 – Mar 14 """
        return ' – '.join(format_skeleton('MMMd', day, locale=get_locale())
            for day in (self.first_day, self.last_day))

class ContentDates:
    """ When the contents of the course of a section open and close, as few as possible: a section
    of the contents takes the place of what is inside it while it has the same date """

    def __init__(self, course: vyg.Course, section: CourseSection):
        self.dates = CourseDates(course, section)
        # Students do not see them
        self.drafts = drafts_of(self.dates.values)

    def materials(self, item: vyg.Material) -> list:
        """ Return the problems and pages of the item, or itself if it is one of them, without the
        drafts """
        if item.type == 'section':
            return [material for _, material in list_materials(item.contents, self.drafts)]
        return [] if item.name in self.drafts else [item]

    def start(self, item: vyg.Material) -> datetime.datetime | None:
        """ Return when the first material of the item opens, or the own start of a section without
        materials, or None if some of them is always open """
        if item.type == 'section' and not list_materials(item.contents):
            return self.dates.nearest_start(item, self.dates.starts)
        starts = [self.dates.nearest_start(material, self.dates.starts)
            for material in self.materials(item)]
        return None if None in starts else min(starts, default=None)

    def finish(self, item: vyg.Material) -> datetime.datetime | None:
        """ Return the last minute of the last exercise of the item, or None if some of them never
        closes, or if it has none. To read a page is no assessment """
        finishes = [self.dates.moments(material).last_minute for material in self.materials(item)
            if material.type == 'problem' or self.dates.values[material.name].points > 0]
        return None if None in finishes else max(finishes, default=None)

    def entries(self, find, usual: str) -> list:
        """ Return the contents with the dates that find(item) gives (start() or finish()), as
        ScheduleEntry[]. The usual time of the day is not told """
        found = []
        def walk(contents: list, prefix: str, shown: datetime.datetime | None):
            """ Add the items whose date is not the one shown, which has a section around them """
            for index, item in enumerate(enabled_contents(contents), 1):
                moment = find(item)
                if moment is not None and moment != shown:
                    found.append(ScheduleEntry(moment,
                        material_label(f'{prefix}{index}', item), usual))
                if item.type == 'section':
                    walk(item.contents, f'{prefix}{index}.', moment)
        walk(self.dates.course.contents, '', None)
        return found

def content_entries(section: CourseSection, course: vyg.Course | None) -> tuple:
    """ Return what opens and what closes in the contents of the version of the course that the
    section shows, None if it cannot be read, as two lists of ScheduleEntry """
    if course is None or not course.contents:
        return [], []
    dates = ContentDates(course, section)
    return dates.entries(dates.start, DAY_START), dates.entries(dates.finish, DAY_END)

def task_entries(section: CourseSection) -> list:
    """ Return the assessment tasks of the section that have dates, as ScheduleEntry[]: an entry for
    each one, or two if it starts and ends in different days, e.g. a project """
    entries, dates = [], TaskDates.of_section(section.id)
    for component in section_scheme(section).task_components():
        for number in range(1, component.task_count + 1):
            start, deadline = dates.get((component.id, number), TaskTimes())
            # A component with a single task is that task, e.g. Project
            name = f'{component.name} {number}' if component.task_count > 1 else component.name
            if start and deadline and start.date() == deadline.date():
                entries.append(ScheduleEntry(start, name, DAY_START, deadline))
                continue
            if start:
                entries.append(ScheduleEntry(start, gettext('%(task)s starts', task=name)
                    if deadline else name, DAY_START))
            if deadline:
                entries.append(ScheduleEntry(deadline, name, DAY_END))
    return entries

def section_weeks(section: CourseSection, starts: list, ends: list) -> list:
    """ Return the weeks of the section, ScheduleWeek[], with what starts and ends in them
    (ScheduleEntry[]): from its first week to its last one, also the ones where nothing happens, or
    none if nothing has a date """
    busy = { week_start(entry.moment.date()) for entry in starts + ends }
    if not busy:
        return []
    calendar = InstitutionCalendar.of_unit(section.institution)
    first, last = min(busy), max(busy)
    opening = section.start_date and week_start(section.start_date)
    if opening:
        first = min(first, opening)
    if section.end_date:
        last = max(last, week_start(section.end_date))
    weeks, number = [], 0
    for index in range((last - first) // WEEK + 1):
        day = first + index * WEEK
        is_free = is_skipped(day, calendar)
        has_number = bool(opening) and day >= opening and not is_free
        number += has_number
        if day in busy or (last - first) // WEEK < MAX_WEEKS:
            weeks.append(ScheduleWeek(number if has_number else None, day,
                break_names(day, calendar), is_free, *(sorted((entry for entry in entries
                    if week_start(entry.moment.date()) == day), key=lambda entry: entry.moment)
                for entries in (starts, ends))))
    return weeks

def break_names(week: datetime.date, calendar: InstitutionCalendar) -> list:
    """ Return the names of the days without lessons in the week of the given first day """
    days = [week + datetime.timedelta(days=number) for number in range(7)]
    is_holy = calendar.skips_holy_week and week == holy_week(week.year)
    return ([gettext('Holy Week')] if is_holy else []) + [item.name for item in calendar.breaks
        if any(map(item.has, days))]
