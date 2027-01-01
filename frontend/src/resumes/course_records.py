""" What VygOJ adds to the résumé of a user (resumes/resume.py): the courses that they took, with
their credits and their grade, the courses that they taught, and the ones where they were
assistants. The two first ones come from the sections of the database and from the version of the
course of each one, so they are always up to date, and the last ones from the copies of
courses/section_assistant.py. The user does not write them """
import datetime
import typing

from flask_babel import gettext

from courses.course_controller import CourseController
from courses.course_section import CourseSection, Enrollment, section_code
from courses.section_assistant import SectionAssistant
from courses.section_calendar import today
from outlines.linked_map import plan_items_of
from resumes.resume import entry_order
from users import Progress

class CourseRecord(typing.NamedTuple):
    """ A course in the résumé of a user who took it or taught it in a section """
    section: CourseSection
    # The version of the course of the section (vyg.Course), or None if it cannot be read
    course: typing.Any
    # The grade of the student in the section (grade_summary() of courses/section_grade.py), only
    # once it ended, since the grade changes until then. VygOJ has no final grades yet (#242)
    grade: dict | None = None
    # The credits of the course in its study plan, or None if the plan tells none
    credits: int | None = None

    def ended(self) -> bool:
        """ Return whether the lessons of the section ended. One without an end date never does """
        return self.section.has_ended()

def newest_first(sections: list) -> list:
    """ Return the sections from the last one that ended or started to the first one. The ones
    without dates are sorted by their year """
    def order(section: CourseSection) -> tuple:
        first_day = datetime.date(section.year or datetime.MINYEAR, 1, 1)
        end = section.end_date or section.start_date or first_day
        return (section.end_date is None and section.start_date is not None, end,
            section.start_date or first_day, section.term, section.id)
    return sorted(sections, key=order, reverse=True)

def credits_of(sections: list) -> dict:
    """ Return the credits of the courses of the sections, {section id: credits}: the ones of the
    study plan whose unit offers the section, or else of the plan in force that has the course. The
    courses out of the plans, and the ones that show no credits, have None """
    items = plan_items_of(list({ section.offered_course_id for section in sections }), today())
    found = {}
    for section in sections:
        places = items[section.offered_course_id]
        item = next((item for item in places if item.plan_id == section.offer.plan_id),
            next(iter(places), None))
        found[section.id] = item.credits if item and item.shows_credits else None
    return found

def section_records(sections: list) -> list:
    """ Return the sections, the newest first, with their versions of their courses, without grades
    (CourseRecord) """
    course_credits = credits_of(sections)
    return [CourseRecord(section, CourseController.section_course(section),
        credits=course_credits[section.id]) for section in newest_first(sections)]

def courses_taken(user_id: int) -> list:
    """ Return the academic record of the user: the courses where they are enrolled, the newest
    first, with their grade in the ones that ended (CourseRecord) """
    records, sections = [], newest_first(Enrollment.sections_of(user_id))
    course_credits = credits_of(sections)
    for section in sections:
        course = CourseController.section_course(section)
        grade = None
        if course and section.has_ended():
            code = section_code(section)
            grades = Progress.of_users(course.name, code, [user_id]).get(user_id, {})
            grade = CourseController.grade_of(course, section, code, grades, user_id)[2]
        records.append(CourseRecord(section, course, grade, course_credits[section.id]))
    return records

def courses_taught(user_id: int) -> list:
    """ Return the sections that the user teaches or taught, the newest first (CourseRecord),
    without the ones that have no students, e.g. to try a course """
    sections = CourseSection.taught_by(user_id)
    students = CourseSection.student_counts(sections)
    # The last version of each course, instead of the one of each section, since only its title is
    # shown, and a professor may have many sections
    return [CourseRecord(section, CourseController.load_course(section.course)
            if section.course else CourseController.section_course(section))
        for section in newest_first([section for section in sections
            if students.get(section.id)])]

def assistantship_entry(assistant: SectionAssistant) -> dict:
    """ Return the section where the user was an assistant as an entry of their work experience, as
    the ones that they write (resumes/resume.py) """
    values = { 'course': assistant.course_title, 'number': f'{assistant.number:03d}',
        'professors': assistant.professor_names }
    entry = {
        'role': gettext('Course assistant'),
        'organization': assistant.place,
        'details': gettext('%(course)s, section %(number)s. Taught by: %(professors)s', **values)
            if assistant.professor_names else gettext('%(course)s, section %(number)s', **values),
    }
    dates = { 'start': assistant.start_date, 'end': assistant.end_date }
    for name, date in dates.items():
        if date:
            entry[f'{name}_year'], entry[f'{name}_month'] = date.year, date.month
        elif assistant.year and not any(dates.values()):
            # A section without dates is of its year, instead of going on
            entry[f'{name}_year'] = assistant.year
    return entry

def assistantships(user_id: int) -> list:
    """ Return the sections where the user is or was an assistant, the newest first, each one as
    (SectionAssistant, its entry of the work experience) """
    return sorted(((assistant, assistantship_entry(assistant))
        for assistant in SectionAssistant.of_user(user_id)), key=lambda item: entry_order(item[1]))
