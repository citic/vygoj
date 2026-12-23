""" What a change of the calendar of an institution (units/institution_calendar.py) does to its
sections, which the administrator sees before it is stored: the dates of their contents that change,
and the contents already closed for their students that would open again. See "Calendar of an
institution" in design/readme.adoc """
import typing

from courses.course_contents import numbered_contents
from courses.course_controller import CourseController
from courses.course_section import CourseSection
from courses.material_dates import CourseDates, date_changes, material_label
from courses.repo_course import RepoCourse
from courses.section_calendar import WEEK, is_skipped, today, week_start
from db import db
from units.academic_unit import AcademicUnit, unit_tree
from units.institution_calendar import InstitutionCalendar

# Most sections whose dates are compared, because each one loads its version of the course. The
# rest are only counted
MAX_COMPARED_SECTIONS = 50
# The sections that ended before these weeks are not looked at: their contents are closed, also
# after the longest breaks move them. The weeks after the end of the others are compared too,
# because a course without duration may plan contents beyond it
ENDED_WEEKS = 26 * WEEK
# How long the weeks of a section without end nor archive dates are compared
ENDLESS_WEEKS = 104 * WEEK

class SectionChanges(typing.NamedTuple):
    """ What changes for the students of a section """
    section: CourseSection
    # The dates that change (DateChange), or None if the version of the course cannot be loaded
    dates: list | None
    # The labels of the problems and pages already closed that open again
    reopened: list

class CalendarChanges(typing.NamedTuple):
    """ What changes in the sections of an institution """
    sections: list
    # How many more sections change some week, beyond MAX_COMPARED_SECTIONS
    others: int

def calendar_changes(institution: AcademicUnit, new_calendar: InstitutionCalendar) \
        -> CalendarChanges:
    """ Return what changes in the current sections of the institution if the given calendar
    replaces the stored one, only of the sections whose dates change """
    old_calendar = InstitutionCalendar.of_unit(institution)
    sections = [section for section in current_sections(institution)
        if changes_weeks(section, old_calendar, new_calendar)]
    changes = [section_changes(section, old_calendar, new_calendar)
        for section in sections[:MAX_COMPARED_SECTIONS]]
    return CalendarChanges([change for change in changes if change.dates != []],
        len(sections[MAX_COMPARED_SECTIONS:]))

def current_sections(institution: AcademicUnit) -> list:
    """ Return the sections with a start date that the units of the institution offer, and that did
    not end long ago (ENDED_WEEKS) """
    unit_ids = [row.unit.id for row in unit_tree(institution)]
    # A null last date, of a section without end, is never before
    last_date = db.func.greatest(CourseSection.end_date, CourseSection.archive_date)
    return db.session.scalars(db.select(CourseSection).join(RepoCourse)
        .where(CourseSection.unit_id.in_(unit_ids),
            CourseSection.start_date.is_not(None),
            db.or_(last_date.is_(None), last_date >= today() - ENDED_WEEKS))
        .order_by(*CourseSection.order())).all()

def changes_weeks(section: CourseSection, old_calendar: InstitutionCalendar,
        new_calendar: InstitutionCalendar) -> bool:
    """ Return whether a week of the section is skipped only in one of the calendars, which is
    found without loading its course """
    dates = [date for date in (section.end_date, section.archive_date) if date]
    last_date = max(dates) + ENDED_WEEKS if dates else section.start_date + ENDLESS_WEEKS
    week = week_start(section.start_date)
    while week <= last_date:
        if is_skipped(week, old_calendar) != is_skipped(week, new_calendar):
            return True
        week += WEEK
    return False

def section_changes(section: CourseSection, old_calendar: InstitutionCalendar,
        new_calendar: InstitutionCalendar) -> SectionChanges:
    """ Return what changes in the section, in the version of the course that it shows """
    course = CourseController.load_course(section.course, section)
    if course is None:
        return SectionChanges(section, None, [])
    old_dates = CourseDates(course, section, institution=old_calendar)
    # Both at the same moment
    new_dates = CourseDates(course, section, now=old_dates.now, institution=new_calendar)
    def is_closed(dates: CourseDates, material) -> bool:
        return dates.state(dates.moments(material)) == 'closed'
    reopened = [material_label(number, material)
        for number, material in numbered_contents(course.contents)
        if material.type != 'section' and is_closed(old_dates, material)
            and not is_closed(new_dates, material)]
    return SectionChanges(section, date_changes(old_dates, new_dates), reopened)
