""" The dates of a section: its lessons, from its start date to its end date, and its archive date,
from which its students only read its course (#96). See "Sections" and "Archived sections" in
design/readme.adoc """
import datetime

from db import db
from courses.section_calendar import local_date, today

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

    def has_ended(self) -> bool:
        """ True if the last day of the lessons of the section, if any, has passed """
        return self.end_date is not None and self.end_date < today()

    def is_archived(self, moment: datetime.datetime = None) -> bool:
        """ True if the archive date of the section, if any, has come at the given moment (this one
        by default). From the beginning of that day, its students only read the course """
        date = local_date(moment) if moment else today()
        return self.archive_date is not None and self.archive_date <= date

    def overlaps(self, other: 'SectionPeriod') -> bool:
        """ True if the periods of both sections share a day. A period goes from the start date to
        the end date, the end of the lessons, not to the archive date, which is often months later,
        when the students who repeat the course are in their new section. A section without a start
        date started always, and one without an end date never ends. A section overlaps with
        itself """
        return all(first.start_date is None or last.end_date is None
            or first.start_date <= last.end_date for first, last in ((self, other), (other, self)))
