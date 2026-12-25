""" When the materials of a course open and close in a section: which date wins, of the ones that
its professor sets by hand (courses/section_deadline.py) and the ones that its calendar finds for
the times of the catalog (courses/section_calendar.py). courses/material_dates.py has how the pages
show them, and courses/student_dates.py the ones of a student with extensions. See "Dates of the
contents" in design/readme.adoc """
import copy
import datetime
import functools
import typing

import vyg

from courses.course_contents import list_materials
from courses.course_section import CourseSection
from courses.material_points import course_values
from courses.section_calendar import MaterialDates, SectionCalendar, time_zone
from courses.section_deadline import SectionDeadline, accepts_deadline
from units.institution_calendar import InstitutionCalendar

# A material is open during the last minute that its deadline names
MINUTE = datetime.timedelta(minutes=1)

class DateRules:
    """ The rules that find when the materials of a version of a course open and close in a
    section. The materials have no dates without a section """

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
        # The names of the materials that open by hand before the section, only for a student
        # (courses/student_dates.py)
        self.early = frozenset()
        # The same moment for every material
        self.now = now or datetime.datetime.now(datetime.timezone.utc)

    def copy(self) -> 'DateRules':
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
        if material.type == 'section' and self.deadline_by_hand(material, deadlines) is None:
            return self.last_finish(material, lambda item: self.nearest_finish(item, deadlines))
        return self.nearest_finish(material, deadlines)

    def by_hand(self, name: str) -> dict:
        """ Return the dates by hand of the material of the given name, as the columns of its row
        (DatesByHand of courses/section_deadline.py), None the automatic ones """
        return { 'start': self.starts.get(name), 'deadline': self.deadlines.get(name) }

    def set_start(self, material: vyg.Material, start: datetime.datetime | None):
        """ Open the material by hand at the start, or at its automatic one if it is the same, or
        None """
        self.starts.pop(material.name, None)
        if start is not None and start != self.nearest_start(material, self.starts):
            self.starts[material.name] = start

    def start_by_hand(self, material: vyg.Material, starts: dict) -> datetime.datetime | None:
        """ Return when the material opens by hand, of the given ones ({name: start}), or None """
        return starts.get(material.name)

    def deadline_by_hand(self, material: vyg.Material, deadlines: dict) \
            -> datetime.datetime | None:
        """ Return the deadline by hand of the material, of the given ones, as finish(), or None """
        return deadlines.get(material.name)

    def bounded_finish(self, _material: vyg.Material, finish: datetime.datetime | None) \
            -> datetime.datetime | None:
        """ Return when something that would close the material at the finish closes it: then in a
        section, but never before the section for a student (courses/student_dates.py) """
        return finish

    def least_finish(self, _material: vyg.Material) -> datetime.datetime | None:
        """ Return the earliest finish that the professor may set for the material, or None if any
        of them, as in a section """
        return None

    def nearest_start(self, material: vyg.Material, starts: dict) -> datetime.datetime | None:
        """ Return the nearest date to the material when something opens, with the given ones by
        hand ({name: start}), as nearest_finish() """
        while material is not None:
            start, time = self.start_by_hand(material, starts), material.get_own_start()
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
            deadline = self.deadline_by_hand(material, deadlines)
            time = material.get_own_finish()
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

    def sets_start(self, material: vyg.Material) -> bool:
        """ True if the material has its own start, by hand or in the catalog """
        return (self.start_by_hand(material, self.starts) is not None
            or self.calendar is not None and material.get_own_start() is not None)

    def sets_finish(self, material: vyg.Material) -> bool:
        """ True if the material has its own finish, by hand or in the catalog """
        return (self.deadline_by_hand(material, self.deadlines) is not None
            or self.calendar is not None and material.get_own_finish() is not None)

    def changes_start(self, material: vyg.Material) -> bool:
        """ True if the material would open at another moment without its start by hand """
        return (self.nearest_start(material, without(self.starts, material.name))
            != self.nearest_start(material, self.starts))

    def changes_finish(self, material: vyg.Material) -> bool:
        """ True if the material would close at another moment without its deadline by hand, or, in
        a section of the contents, if it would give another one to what is inside it """
        others = without(self.deadlines, material.name)
        return any(finish(material, others) != finish(material, self.deadlines)
            for finish in (self.nearest_finish, self.finish))

def changed_by_hand(old: DateRules, new: DateRules) -> dict:
    """ Return the dates by hand of the new dates that are not the ones of the old ones, as {name:
    DateRules.by_hand()} """
    names = { **old.starts, **old.deadlines, **new.starts, **new.deadlines }
    return { name: new.by_hand(name) for name in names if new.by_hand(name) != old.by_hand(name) }

def without(dates: dict, *names) -> dict:
    """ Return the dates by hand ({name: moment}) without the ones of the materials of the given
    names """
    return { name: moment for name, moment in dates.items() if name not in names }
