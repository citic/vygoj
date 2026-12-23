""" The calendar of an institution: the days without lessons of its sections, which are Holy Week,
if the institution keeps it, and its breaks, such as vacations and holidays, which administrators
write in its page (units/calendar_controller.py). Every unit of the institution has the same
calendar. The calendars of the sections skip the weeks with few lessons left
(courses/section_calendar.py). See "Calendar of an institution" in design/readme.adoc """

import collections
import datetime

from db import db
from units.academic_unit import AcademicUnit

# Longest name of a break, the size of its column
MAX_BREAK_NAME_LENGTH = 64
# Most days of a break, which is shorter than a year so the ones that repeat do not overlap with
# themselves, and most breaks of an institution
MAX_BREAK_DAYS = 120
MAX_BREAKS = 100

class LessonBreak(db.Model):
    """ Consecutive days without lessons of an institution: a holiday, or some weeks of vacations.
    A yearly break repeats on the same days of each year, from its first ones on, so adding it
    does not change the dates of earlier sections """
    __tablename__ = 'lesson_breaks'
    __table_args__ = (
        db.CheckConstraint("name <> ''", name='lesson_breaks_name_check'),
        db.CheckConstraint('last_day >= first_day', name='lesson_breaks_last_day_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    institution_id = db.Column(db.Integer, db.ForeignKey('academic_units.id', ondelete='CASCADE'),
        nullable=False, index=True)
    name = db.Column(db.String(MAX_BREAK_NAME_LENGTH), nullable=False)
    # Both are days of the break
    first_day = db.Column(db.Date, nullable=False)
    last_day = db.Column(db.Date, nullable=False)
    yearly = db.Column(db.Boolean, nullable=False, default=False)

    def values(self) -> dict:
        """ Return the break for the form of a section and for the activity log """
        return { 'name': self.name, 'first_day': self.first_day.isoformat(),
            'last_day': self.last_day.isoformat(), 'yearly': self.yearly }

    def days(self) -> list:
        """ Return the days of the break, the first ones if it repeats """
        return [self.first_day + datetime.timedelta(days=number)
            for number in range((self.last_day - self.first_day).days + 1)]

class InstitutionCalendar:
    """ The days without lessons of an institution, by default none """

    def __init__(self, skips_holy_week: bool = False, breaks: list = ()):
        """ The calendar with Holy Week, if the institution has no lessons then, and the given
        breaks (LessonBreak), stored or not """
        self.skips_holy_week = skips_holy_week
        self.breaks = sorted(breaks, key=lambda item: (item.first_day, item.last_day, item.name))
        # The days of the breaks that do not repeat, and the ones of the yearly breaks, as {(month,
        # day): the first time}, so knowing whether a day is free does not depend on how many
        # breaks there are
        self.days = { day for item in self.breaks if not item.yearly for day in item.days() }
        self.yearly_days = {}
        for item in self.breaks:
            for day in item.days() if item.yearly else ():
                self.add_yearly(day.month, day.day, day)
                # The days of a break may have no February 29, but it has one in the leap years
                if (day.month, day.day) == (3, 1) and day > item.first_day:
                    self.add_yearly(2, 29, day)

    def add_yearly(self, month: int, number: int, first: datetime.date):
        """ Keep that the day of the month is free each year from the given date on """
        self.yearly_days[month, number] = min(first,
            self.yearly_days.get((month, number), datetime.date.max))

    @staticmethod
    def of_unit(unit: AcademicUnit | None) -> 'InstitutionCalendar':
        """ Return the calendar of the institution of the unit, or one without breaks for None """
        if unit is None:
            return InstitutionCalendar()
        institution = unit.institution()
        return InstitutionCalendar(institution.skips_holy_week, db.session.scalars(
            db.select(LessonBreak).filter_by(institution_id=institution.id)).all())

    def is_free(self, day: datetime.date) -> bool:
        """ Return whether a break has the day. Holy Week is a week, not some days
        (courses/section_calendar.py) """
        first = self.yearly_days.get((day.month, day.day))
        return day in self.days or (first is not None and first <= day)

    def values(self) -> dict:
        """ Return the calendar for the form of a section and to compare two of them """
        return { 'skips_holy_week': self.skips_holy_week,
            'breaks': [item.values() for item in self.breaks] }

    def store_in(self, institution: AcademicUnit):
        """ Replace the calendar of the institution with this one, whose breaks are not stored
        yet, without the commit """
        institution.skips_holy_week = self.skips_holy_week
        db.session.execute(db.delete(LessonBreak).filter_by(institution_id=institution.id))
        for item in self.breaks:
            item.institution_id = institution.id
            db.session.add(item)

def institution_calendars() -> dict:
    """ Return the calendars of all the institutions, as {id of the institution: calendar} """
    breaks = collections.defaultdict(list)
    for item in db.session.scalars(db.select(LessonBreak)):
        breaks[item.institution_id].append(item)
    institutions = db.session.execute(db.select(AcademicUnit.id, AcademicUnit.skips_holy_week)
        .where(AcademicUnit.parent_id.is_(None)))
    return { institution_id: InstitutionCalendar(skips_holy_week, breaks[institution_id])
        for institution_id, skips_holy_week in institutions }
