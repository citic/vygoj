""" The dates of a section: its lessons, from its start date to its end date, and its archive date,
from which its students only read its course (#96). See "Sections" and "Archived sections" in
design/readme.adoc """
import datetime

from db import db
from courses.section_calendar import local_date, today

def period_name(year: int, term: str) -> str:
    """ Return the name of a term of a year, e.g. 2026-I, or 2026 without term, I without year (0),
    or an empty text without both """
    return '-'.join(part for part in (str(year) if year else '', term) if part)

class SectionPeriod:
    """ The part of a section (CourseSection) about its dates, which count in the time zone of the
    judge """

    # The form of the section requires the start date, null only in the sections made before it did.
    # The other dates are optional: without them, the section is available forever
    start_date = db.Column(db.Date)
    end_date = db.Column(db.Date)
    archive_date = db.Column(db.Date)

    def has_started(self) -> bool:
        """ True if the start date of the section, if any, has come, so users may enroll """
        return self.start_date is None or self.start_date <= today()

    def last_day(self) -> datetime.date | None:
        """ Return the last day of the lessons of the section: its end date, or the day before its
        archive date if it is archived sooner, e.g. because its professor left it (#97), or None if
        it never ends """
        if self.archive_date is None:
            return self.end_date
        last_open = self.archive_date - datetime.timedelta(days=1)
        return last_open if self.end_date is None else min(self.end_date, last_open)

    def has_ended(self) -> bool:
        """ True if the last day of the lessons of the section, if any, has passed """
        last_day = self.last_day()
        return last_day is not None and last_day < today()

    def is_archived(self, moment: datetime.datetime = None) -> bool:
        """ True if the archive date of the section, if any, has come at the given moment (this one
        by default). From the beginning of that day, its students only read the course """
        date = local_date(moment) if moment else today()
        return self.archive_date is not None and self.archive_date <= date

    def closed_early(self) -> bool:
        """ True if the section is archived since before the end of its lessons, or without one, so
        its students go on in another section of the same dates (#97) """
        return self.is_archived() and self.last_day() != self.end_date

    def overlaps(self, other: 'SectionPeriod') -> bool:
        """ True if the periods of both sections share a day. A period goes from the start date to
        the end of the lessons (last_day()), not to the archive date, which is often months later,
        when the students who repeat the course are in their new section. A section without a start
        date started always, and one that is neither ended nor archived some day never ends """
        return all(first.start_date is None or last_day is None or first.start_date <= last_day
            for first, last_day in ((self, other.last_day()), (other, self.last_day())))

    def outlasts(self, other: 'SectionPeriod') -> bool:
        """ True if the lessons of the section end after the ones of the other one """
        last_day, other_day = self.last_day(), other.last_day()
        return other_day is not None and (last_day is None or last_day > other_day)
