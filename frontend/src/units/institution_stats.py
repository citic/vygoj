""" The statistics of the institutions that everybody sees in their list and in their pages (#257):
how many units, professors, degrees, courses, sections, and students they have, which with their
name and type tell a student how much an institution offers. The database counts them for all the
institutions at once. See "Statistics of the institutions" in design/readme.adoc """
import datetime
import typing

from flask_babel import lazy_gettext

from courses.course_section import NO_YEAR, CourseSection, Enrollment, expected_end
from courses.section_calendar import today
from db import db
from degrees.degree import TERM_MONTHS, UNIT_LEVELS, Degree, StudyPlan
from degrees.plan_course import PlanCourse
from units.academic_unit import unit_counts
from units.unit_professor import FORMER_STATUSES, UnitProfessor
from users import User

# Days before today whose sections, and their students, count. A year, so an institution keeps them
# between two terms
RECENT_DAYS = 365

class InstitutionStats(typing.NamedTuple):
    """ How many of each an institution has """
    # The units inside it, at any level
    units: int = 0
    # The users who work in any of its units now, as their heads say, with a public name
    professors: int = 0
    # The careers, and the different courses of any study plan, only the ones of published plans
    degrees: int = 0
    courses: int = 0
    # The sections with lessons in the last RECENT_DAYS, and the different users enrolled in them
    sections: int = 0
    students: int = 0

    def named(self) -> list:
        """ Return the statistics with their names, as [(field, name, number)] """
        return [(field, STAT_NAMES[field], number) for field, number in self._asdict().items()]

# Names of the statistics
STAT_NAMES = {
    'units': lazy_gettext('Units'),
    'professors': lazy_gettext('Professors'),
    'degrees': lazy_gettext('Degrees'),
    'courses': lazy_gettext('Courses'),
    'sections': lazy_gettext('Sections'),
    'students': lazy_gettext('Students'),
}

def recent_condition():
    """ Return the SQL condition of the sections that had lessons some day of the last RECENT_DAYS.
    One of an offer that nobody configured may have no dates: it starts with its term, or always
    without year, and ends as expected_end() tells """
    date = today()
    started = db.func.coalesce(CourseSection.start_date, db.case((CourseSection.year != NO_YEAR,
        db.func.make_date(CourseSection.year, db.case(TERM_MONTHS, value=CourseSection.term), 1))))
    ended = db.func.coalesce(
        db.func.least(CourseSection.end_date, CourseSection.archive_date), expected_end(started))
    return db.and_(CourseSection.shown_condition(),
        db.or_(started.is_(None), started <= date),
        db.or_(ended.is_(None), ended >= date - datetime.timedelta(days=RECENT_DAYS)))

def institution_stats(institution_id: int = None) -> dict:
    """ Return the statistics of every institution, or only of the one of the given id, as
    {institution id: InstitutionStats} """
    def count(column, item, joins: tuple, *conditions) -> dict:
        """ Return the number of different items of each institution, as {institution id: number},
        from the columns of the id of the institution and of the item, whose tables the
        relationships of joins link, only the ones that meet the SQL conditions """
        query = db.select(column, db.func.count(item.distinct())).where(*conditions,
            column.is_not(None) if institution_id is None else column == institution_id)
        for relationship in joins:
            query = query.join(relationship)
        return dict(db.session.execute(query.group_by(column)).all())

    published = StudyPlan.start_year.is_not(None)
    counts = {
        'units': unit_counts(institution_id),
        'professors': count(UnitProfessor.institution_id, UnitProfessor.user_id,
            (UnitProfessor.user,), UnitProfessor.status.not_in(FORMER_STATUSES),
            User.public_name_condition()),
        'degrees': count(Degree.institution_id, Degree.id, (Degree.plans,), published,
            Degree.level.not_in(UNIT_LEVELS)),
        'courses': count(Degree.institution_id, PlanCourse.course_id,
            (Degree.plans, StudyPlan.courses), published),
        'sections': count(CourseSection.institution_id, CourseSection.id, (),
            recent_condition()),
        'students': count(CourseSection.institution_id, Enrollment.user_id,
            (Enrollment.section,), recent_condition(), Enrollment.is_active()),
    }
    # Every institution has its number of units, also 0
    return { key: InstitutionStats(**{ name: numbers.get(key, 0)
        for name, numbers in counts.items() }) for key in counts['units'] }
