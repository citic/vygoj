""" The sections that the academic units assign to their professors in the offers of courses
(offers/plan_offer.py), once these ones are published: the ones that a professor may still open with
one of their courses, which their home page lists, and the professors who teach the sections of a
unit. See "Opening a section of an offer" in design/readme.adoc """
import itertools

from sqlalchemy.orm import joinedload, selectinload

from courses.course_section import DURATION_WEEKS, TERMS, CourseSection
from courses.offered_section import SectionProfessor, taught_ids
from courses.section_calendar import today
from db import db
from degrees.plan_course import InstitutionCourse
from offers.plan_offer import PlanOffer

def published():
    """ Return the SQL condition of the sections of the offers that everybody sees """
    return CourseSection.offer_id.in_(db.select(PlanOffer.id)
        .where(PlanOffer.published_at.is_not(None)))

def to_open():
    """ Return the SQL condition of the sections that no professor opened and whose term has not
    passed: until twice their weeks after they start, when the form of a section suggests to archive
    them, or until the end of their year if the unit did not tell when they start. The third term
    of a year is often in the first months of the next one """
    date = today()
    weeks = db.func.coalesce(CourseSection.weeks,
        db.case(DURATION_WEEKS, value=CourseSection.duration))
    in_year = db.or_(CourseSection.year >= date.year,
        db.and_(CourseSection.year == date.year - 1, CourseSection.term == TERMS[-1]))
    return db.and_(CourseSection.course_id.is_(None), db.or_(
        CourseSection.start_date + weeks * 14 >= date,
        db.and_(CourseSection.start_date.is_(None), in_year)))

def assigned_courses(user_id: int) -> list:
    """ Return the sections that the user may open, from the first term to the last one, as
    [{'offered_course': InstitutionCourse, 'sections': [CourseSection]}], one for each course and
    term """
    sections = db.session.scalars(db.select(CourseSection).join(CourseSection.offered_course)
        .options(joinedload(CourseSection.offered_course), selectinload(CourseSection.lessons))
        .where(published(), to_open(), CourseSection.id.in_(taught_ids(user_id)))
        .order_by(CourseSection.year, CourseSection.term, InstitutionCourse.code,
            InstitutionCourse.id, CourseSection.number, CourseSection.campus_code)).all()
    return [{ 'offered_course': group[0].offered_course, 'sections': group }
        for _, items in itertools.groupby(sections,
            key=lambda section: (section.year, section.term, section.offered_course_id))
        if (group := list(items))]

def current_professors(condition):
    """ Return the query of the ids of the professors of the sections that meet the SQL condition
    and have not ended, also the ones of the published offers that nobody opened yet """
    return db.select(SectionProfessor.user_id).join(CourseSection,
        CourseSection.id == SectionProfessor.section_id).where(condition, db.or_(
            db.and_(CourseSection.course_id.is_not(None), CourseSection.ongoing_condition()),
            db.and_(published(), to_open()))).distinct()
