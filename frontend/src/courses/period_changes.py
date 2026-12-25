""" What the form of a section does to the dates of its contents when its professor changes its
start date, its end date, or its institution, which may have another calendar (#238).
While the students have no progress, the professor is still preparing the section, so the dates
move without asking; later, the professor sees first the ones that change, and confirms them, but
for the start date of an indefinite section, which students join at any time. See "Dates of the
contents" in design/readme.adoc """
import datetime
import typing

from courses.course_controller import CourseController
from courses.course_section import INDEFINITE, CourseSection
from courses.material_dates import CourseDates, access_changes, date_changes
from courses.section_progress import has_progress
from units.academic_unit import AcademicUnit
from units.institution_calendar import InstitutionCalendar

class PeriodChanges(typing.NamedTuple):
    """ What changes for the students of a section with other dates or another institution """
    # The dates that change (DateChange), or None if the version of the course cannot be loaded
    dates: list | None
    # The labels of the problems and pages that open again, and the ones that close
    # (AccessChanges)
    reopened: list
    closed: list

def period_changes(section: CourseSection, start_date: datetime.date | None,
        end_date: datetime.date | None, institution_id: int | None, duration: str
        ) -> PeriodChanges | None:
    """ Return what the given values of the form change in the dates of the contents of the stored
    section, which is not changed, or None if its professor has nothing to confirm: no date changes,
    only the start date of a section that is and stays indefinite, or no student has progress in the
    section """
    old_calendar = InstitutionCalendar.of_unit(section.institution)
    new_calendar = InstitutionCalendar.of_unit(AcademicUnit.find(institution_id))
    keeps_start = start_date == section.start_date or section.duration == duration == INDEFINITE
    keeps_others = ((end_date, new_calendar.values())
        == (section.end_date, old_calendar.values()))
    if (keeps_start and keeps_others) or not has_progress(section):
        return None
    course = CourseController.load_course(section.course, section)
    if course is None:
        return PeriodChanges(None, [], [])
    # The same section with the new dates, out of the session of the database, so nothing stores it.
    # It keeps the id, by which its dates by hand are found
    new_section = CourseSection(id=section.id, start_date=start_date, end_date=end_date,
        assessment_scheme_id=section.assessment_scheme_id)
    old_dates = CourseDates(course, section, institution=old_calendar)
    # Both at the same moment
    new_dates = CourseDates(course, new_section, now=old_dates.now, institution=new_calendar)
    dates = date_changes(old_dates, new_dates)
    return PeriodChanges(dates, *access_changes(old_dates, new_dates)) if dates else None
