""" What the form of a section does to the dates of its contents when its professor changes its
start date, its end date, its institution, which may have another calendar (#238), or its repo.
While the students have no progress, the professor is still preparing the section, so the dates
move without asking; later, the professor sees first the ones that change, and confirms them, but
for the start date of an indefinite section, which students join at any time. See "Dates of the
contents" in design/readme.adoc """
import datetime
import typing

import vyg
from courses.course_controller import CourseController
from courses.course_section import INDEFINITE, CourseSection
from courses.material_dates import CourseDates, access_changes, date_changes
from courses.section_progress import has_progress
from units.academic_unit import AcademicUnit
from units.institution_calendar import InstitutionCalendar

# The fields of the form of a section that change the dates of its contents
PERIOD_FIELDS = ('start_date', 'end_date', 'institution_id', 'duration')

class PeriodChanges(typing.NamedTuple):
    """ What changes for the students of a section with other dates, institution, or repo """
    # The dates that change (DateChange), or None if the version of the course cannot be loaded
    dates: list | None
    # The labels of the problems and pages that open again, and the ones that close
    # (AccessChanges)
    reopened: list
    closed: list

def keeps_period(section: CourseSection, period: dict) -> bool:
    """ Return whether the given values of the form keep the dates of the section, or change only
    the start date of one that is and stays indefinite """
    return period['end_date'] == section.end_date and (period['start_date'] == section.start_date
        or section.duration == period['duration'] == INDEFINITE)

def period_changes(section: CourseSection, period: dict, now: datetime.datetime,
        moved: bool = False, new_course: vyg.Course | None = None) -> PeriodChanges | None:
    """ Return what the given values of the form (PERIOD_FIELDS), and the course of another repo if
    the section moves to it (moved), change in the dates of the contents of the stored section,
    which is not changed, at the moment now, the same one for all the sections that change at once,
    so their equal changes are equal, or None if its professor has nothing to confirm: no date
    changes, only the start date of a section that is and stays indefinite, or no student has
    progress in the section """
    old_calendar = InstitutionCalendar.of_unit(section.institution)
    new_calendar = InstitutionCalendar.of_unit(AcademicUnit.find(period['institution_id']))
    if (not moved and keeps_period(section, period)
            and new_calendar.values() == old_calendar.values()) or not has_progress(section):
        return None
    course = CourseController.section_course(section)
    new_course = new_course if moved else course
    if course is None or new_course is None:
        return PeriodChanges(None, [], [])
    # The same section with the new dates, out of the session of the database, so nothing stores it.
    # It keeps the id, by which its dates by hand are found
    new_section = CourseSection(id=section.id, start_date=period['start_date'],
        end_date=period['end_date'], assessment_scheme_id=section.assessment_scheme_id)
    old_dates = CourseDates(course, section, now, old_calendar)
    new_dates = CourseDates(new_course, new_section, now, new_calendar)
    dates = date_changes(old_dates, new_dates)
    if not dates:
        return None
    # The contents of two repos are not compared one by one: the dates tell which ones change
    return PeriodChanges(dates, *(([], []) if moved else access_changes(old_dates, new_dates)))
