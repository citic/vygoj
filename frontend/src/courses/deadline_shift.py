""" The changes of the dates by hand of a section (courses/section_deadline.py), or of one of its
students (courses/student_deadline.py): the deadline of a material and when it opens, and the ones
that follow it, which shift the same days as its deadline if the professor asks for it, e.g. when
the section loses a week of lessons (#235). See "Shift of the deadlines" and "Opening of a
material" in design/readme.adoc """
import datetime
import typing

import vyg
from flask_babel import gettext

from courses.course_contents import enabled_contents, list_materials, numbered_contents
from courses.date_rules import MINUTE, changed_by_hand
from courses.material_dates import CourseDates
from courses.section_calendar import LAST_YEAR, add_days
from courses.section_deadline import DeadlineChange, accepts_deadline

# The time of the day of a deadline may change with its day, and a day has up to 25 hours, when the
# clocks go back
LONGEST_DAY = datetime.timedelta(hours=25)

class DeadlineError(Exception):
    """ A change that cannot be done, with the reason for the professor """

def changed_dates(dates: CourseDates, material: vyg.Material, change: DeadlineChange) \
        -> CourseDates:
    """ Return the dates of the section, or of the student, after the change of the dates of the
    material, or the given ones if it changes nothing, e.g. when its request arrives twice. Raise
    DeadlineError if it cannot be done """
    new_dates = dates.copy()
    if 'deadline' in change.dates:
        change_deadline(dates, new_dates, material, change)
    if 'start' in change.dates:
        change_start(dates, new_dates, material, change.dates['start'])
    by_hand = material.name in new_dates.starts or material.name in new_dates.deadlines
    if by_hand and never_opens(new_dates, material):
        raise DeadlineError(gettext('The deadline must be after the date when it opens.'))
    return new_dates if changed_by_hand(dates, new_dates) else dates

def never_opens(dates: CourseDates, material: vyg.Material) -> bool:
    """ Return whether the material would close before it opens """
    start, finish = dates.moments(material)
    return start is not None and finish is not None and finish <= start

def change_deadline(dates: CourseDates, new_dates: CourseDates, material: vyg.Material,
        change: DeadlineChange):
    """ Change the deadline of the material in the new dates, which are a copy of the given ones,
    and shift the ones that follow it if asked to. Raise DeadlineError if it cannot be done """
    name, deadline = material.name, change.dates['deadline']
    least = dates.least_finish(material)
    if deadline and least and deadline + MINUTE < least:
        raise DeadlineError(gettext('The deadline of a student cannot be before the one of the'
            ' section.'))
    new_dates.deadlines.pop(name, None)
    if deadline:
        new_dates.deadlines[name] = deadline
    if change.shift_days:
        shift_deadlines(dates, new_dates, material, change)
        return
    if least and not new_dates.changes_finish(material):
        # The date of the section is not an extension for the student
        new_dates.deadlines.pop(name, None)
    if deadline is None and never_opens(new_dates, material):
        # A start by hand that moved with the deadline goes back with it
        new_dates.set_start(material, None)

def shift_deadlines(dates: CourseDates, new_dates: CourseDates, material: vyg.Material,
        change: DeadlineChange):
    """ Shift the dates that follow the deadline of the material, which the new dates have already,
    unless an equal request did it. Raise DeadlineError if they cannot """
    name, deadline = material.name, change.dates['deadline']
    if deadline:
        # It may be the automatic one already
        repeated = deadline + MINUTE == dates.moments(material).finish
    else:
        repeated = name not in dates.deadlines and name not in dates.starts
    if repeated:
        new_dates.deadlines = dict(dates.deadlines)
        return
    if deadline is None and name not in dates.early:
        new_dates.set_start(material, None)
    DeadlineShift(dates, new_dates, material, change.shift_days).apply()

def change_start(dates: CourseDates, new_dates: CourseDates, material: vyg.Material,
        start: datetime.datetime | None):
    """ Open the material at the start in the new dates, or at its automatic one if None. Raise
    DeadlineError if it cannot, e.g. because it opened after the professor loaded the page, or if
    something inside it with its own deadline would never open """
    before = new_dates.by_hand(material.name)
    new_dates.set_start(material, start)
    if new_dates.by_hand(material.name) == before:
        return
    if not dates.may_change_start(material):
        raise DeadlineError(gettext('The deadlines changed meanwhile. Reload the page and try'
            ' again.'))
    if any(never_opens(new_dates, item) for _, item in list_materials(material.contents)):
        raise DeadlineError(gettext('Some of its exercises would close before they open. Shift the'
            ' next deadlines too.'))

class DeadlineShift:
    """ The shift of the problems and pages that close after a material, by their dates, not by
    their order in the contents, and of the ones inside it with their own dates, when its deadline
    changes some days. Each one keeps the time of its day, and the ones that have not opened open
    those days later or earlier too. The ones that closed stay.

    A date by hand is set where the material had it, by hand or in the catalog, so a unit still
    gives its deadline to its problems.

    In the dates of a student, all of them are the ones of the student, over the ones of the
    section, and none goes before them (StudentDates of courses/student_dates.py). What opens
    earlier for the student keeps its start, which the professor chose apart from the others """

    def __init__(self, old: CourseDates, new: CourseDates, edited: vyg.Material, days: int):
        """ The shift of the old dates by the days, not zero, in the new ones, which have the
        change of the edited material already """
        self.old, self.new = old, new
        self.edited = edited
        self.days = days
        # When the edited material closed, and when it closes now. The deadlines inside a section
        # that goes back to its automatic one go back with it
        self.finish = old.moments(edited).finish
        self.new_finish = (new.moments(edited).finish if edited.name in new.deadlines
            else old.restored_finish(edited))
        # The finish of what takes it from the edited material
        self.given_finish = new.given_moments(edited).finish
        # The names of the materials whose dates by hand change
        self.changed = { edited.name }

    def apply(self):
        """ Shift the dates. Raise DeadlineError if they cannot """
        # The page shows other dates than the ones of the section, e.g. changed in another window
        if (self.finish is None or self.new_finish is None or abs(self.new_finish
                - add_days(self.finish, self.days)) > LONGEST_DAY):
            raise DeadlineError(gettext('The deadlines changed meanwhile. Reload the page and try'
                ' again.'))
        course = self.old.course
        start = self.old.moments(self.edited).start
        if (self.edited.name in self.new.deadlines and start and start > self.old.now
                and self.edited.name not in self.old.early):
            self.new.starts[self.edited.name] = add_days(start, self.days)
        for material in (course, *(item for _, item in numbered_contents(course.contents))):
            if material is self.edited:
                continue
            start, finish = self.old.given_moments(material)
            if (self.old.sets_start(material) and start and start > self.old.now
                    and material.name not in self.old.early):
                self.shift_start(material, add_days(start, self.days))
            if self.old.sets_finish(material) and finish and self.moves(finish, material):
                self.shift_finish(material,
                    self.old.bounded_finish(material, add_days(finish, self.days)))
        # The automatic deadline of a problem or page may be the one of a section that shifted. A
        # section follows its last activity
        if (self.edited.type != 'section'
                and self.new.moments(self.edited).finish != self.new_finish):
            self.new.deadlines[self.edited.name] = self.new_finish - MINUTE
        self.drop_automatic()
        self.check()

    def is_inside(self, material: vyg.Material) -> bool:
        """ True if the edited material contains the given one """
        while material is not None:
            if material is self.edited:
                return True
            material = material.get_parent()
        return False

    def moves(self, finish: datetime.datetime, material: vyg.Material) -> bool:
        """ True if what the material closes at the finish shifts: it is open, and closes after the
        edited material, or is inside it """
        return finish > self.old.now and (finish > self.finish or self.is_inside(material))

    def shifts(self, material: vyg.Material) -> bool:
        """ True if the material shifts, by its finish, or by its start if it never closes """
        start, finish = self.old.moments(material)
        if finish is not None:
            return self.moves(finish, material)
        return start is not None and (start >= self.finish or self.is_inside(material))

    def heirs(self, material: vyg.Material, sets: typing.Callable) -> list:
        """ Return what is right inside the section of the contents, or the course, that takes its
        date, which the function tells whether a material sets """
        return [item for item in enabled_contents(material.contents)
            if item is not self.edited and not sets(item)]

    def takers(self, material: vyg.Material, sets: typing.Callable) -> list:
        """ Return the problems and pages that take the date of the material, itself if it is one of
        them """
        if material.type not in ('section', 'course'):
            return [material]
        return [taker for item in self.heirs(material, sets) for taker in self.takers(item, sets)]

    def shift_start(self, material: vyg.Material, start: datetime.datetime):
        """ Set the new start of the problems and pages that take the one of the material and that
        shift, in the material if all of them do """
        takers = self.takers(material, self.old.sets_start)
        shifting = [self.shifts(taker) for taker in takers]
        if not takers:
            # Nothing takes it, but the page shows when the section opens
            shifting = [self.old.sets_start(material) and self.shifts(material)]
        if all(shifting) and self.is_stored(material):
            self.new.starts[material.name] = start
            self.changed.add(material.name)
        elif any(shifting):
            for item in self.heirs(material, self.old.sets_start):
                self.shift_start(item, start)

    def shift_finish(self, material: vyg.Material, finish: datetime.datetime):
        """ Set the new finish of the problems and pages that take the one of the material, in the
        material, but not in a section without a deadline by hand if it would show another one than
        its last activity, which it follows """
        follows = (material.type in ('section', 'course')
            and self.old.deadline_by_hand(material, self.old.deadlines) is None)
        if follows and not self.takers(material, self.old.sets_finish):
            return
        if self.is_stored(material) and not (follows
                and self.old.last_finish(material, self.target_finish) != finish):
            self.new.deadlines[material.name] = finish - MINUTE
            self.changed.add(material.name)
            return
        for item in self.heirs(material, self.old.sets_finish):
            self.shift_finish(item, finish)

    def is_stored(self, material: vyg.Material) -> bool:
        """ True if the material may have dates by hand. The course has none """
        return material.type != 'course' and accepts_deadline(material)

    def takes_edited(self, material: vyg.Material) -> bool:
        """ True if the material closes when the edited one says, or is the edited one """
        while material not in (None, self.edited) and not self.old.sets_finish(material):
            material = material.get_parent()
        return material is self.edited

    def target_finish(self, material: vyg.Material) -> datetime.datetime | None:
        """ Return when the problem or page will close """
        if self.takes_edited(material):
            return self.given_finish
        finish = self.old.moments(material).finish
        if finish is None or not self.moves(finish, material):
            return finish
        return self.old.bounded_finish(material, add_days(finish, self.days))

    def drop_automatic(self):
        """ Remove the new dates by hand that are the automatic ones, e.g. when the professor takes
        back a shift, so the materials follow the catalog again, or the section of the student """
        new = self.new
        for _, material in numbered_contents(new.course.contents):
            if material.name not in self.changed:
                continue
            if not new.changes_start(material):
                new.starts.pop(material.name, None)
            if not new.changes_finish(material):
                new.deadlines.pop(material.name, None)

    def check(self):
        """ Raise DeadlineError if a shift to earlier dates closes others that are open, or if one
        to later dates leaves the years of the calendars """
        if any(self.old.state(self.old.moments(material)) != 'closed'
                and self.new.state(self.new.moments(material)) == 'closed'
                for _, material in list_materials(self.old.course.contents)
                if not self.takes_edited(material)):
            raise DeadlineError(gettext('The other deadlines cannot shift, because some of them'
                ' would have passed. Change only this one.'))
        if any(moment.year > LAST_YEAR
                for moment in (*self.new.starts.values(), *self.new.deadlines.values())):
            raise DeadlineError(gettext('The deadline is not valid.'))
