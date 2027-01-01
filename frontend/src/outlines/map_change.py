""" What a change of the outlines or of the study plans does to the sections that already work with
the concepts of their courses: an outline is not published nor withdrawn if a section would lose
concepts that its students were assessed in, and the grades of the students are calculated again
with the new concepts. See "Concepts of the outlines" in design/readme.adoc """
import collections
import datetime

from flask_babel import get_locale

from courses.concept_assessment import ConceptAssessment
from courses.course_controller import CourseController
from courses.course_grade import CourseGrade, store_grades
from courses.course_section import CourseSection, section_code
from db import db
from degrees.degree import StudyPlan
from degrees.plan_course import InstitutionCourse, PlanCourse, bare_code
from degrees.requisites import all_codes, parse_requisites
from outlines.course_outline import term_day

def requiring_courses(institution_id: int, course_ids: list) -> set:
    """ Return the ids of the courses of the institution that require some of the given ones in any
    of its study plans, directly or through others, and the given ones """
    codes, requiring = {}, collections.defaultdict(set)
    for course_id, code, *texts in db.session.execute(db.select(InstitutionCourse.id,
            InstitutionCourse.code, PlanCourse.requisites, PlanCourse.corequisites)
            .join(PlanCourse, PlanCourse.course_id == InstitutionCourse.id)
            .where(InstitutionCourse.institution_id == institution_id)):
        codes[course_id] = bare_code(code)
        for text in texts:
            for needed in all_codes(parse_requisites(text)):
                requiring[bare_code(needed)].add(course_id)
    found, pending = set(course_ids), list(course_ids)
    while pending:
        new = requiring[codes.get(pending.pop(), '')] - found
        found |= new
        pending += new
    return found

def graded_sections(institution_id: int, course_ids: list) -> list:
    """ Return the sections whose students have grades, of the given courses of the institution and
    of the ones that require them, whose concepts they reassess """
    return db.session.scalars(db.select(CourseSection).where(
        CourseSection.offered_course_id.in_(requiring_courses(institution_id, course_ids)),
        CourseSection.id.in_(db.select(CourseGrade.section_id)
            .where(CourseGrade.section_id.is_not(None)))).order_by(CourseSection.id)).all()

def refresh_grades(institution_id: int, course_ids: list):
    """ Calculate again the grades of the sections that have not ended of the given courses, and of
    the ones that require them, after the commit of a change of their requisites """
    # A list of ids, since each store commits, which expires the sections
    for section_id in [section.id for section in graded_sections(institution_id, course_ids)
            if not section.has_ended()]:
        store_grades(section_id)

def refresh_plan(plan: StudyPlan):
    """ Calculate again the grades of the sections that have not ended of the courses of the plan,
    after the commit of a change of many of them, or of its start """
    refresh_grades(plan.degree.institution_id, [item.course_id for item in plan.courses
        if item.course_id])

class OutlineChange:
    """ The change of the published outlines of some courses, from a date on """

    def __init__(self, institution_id: int, course_ids: list, date: datetime.date):
        """ Before the change: take the sections that it may affect, and their assessed concepts """
        sections = [section for section in graded_sections(institution_id, course_ids)
            if term_day(section.year, section.term) >= date]
        self.section_ids = [section.id for section in sections]
        assessed = assessed_codes(sections)
        self.sections = [section for section in sections if assessed[section.id]]
        self.concepts = { section.id: { code: name for code, name in names_of(section).items()
            if code in assessed[section.id] } for section in self.sections }

    def lost_concepts(self) -> dict:
        """ Return the assessed concepts that the sections would lose, in the transaction of the
        change, {name of the section: names of the concepts}, once the curriculum_guid of the
        institution is another one """
        lost = {}
        for section in self.sections:
            kept = names_of(section)
            names = [name for code, name in self.concepts[section.id].items() if code not in kept]
            if names:
                lost[f'{section.course_name} {section_code(section)}'] = names
        return lost

    def store_grades(self):
        """ Calculate again the grades of the sections, after the commit of the change """
        for section_id in self.section_ids:
            store_grades(section_id)

def assessed_codes(sections: list) -> dict:
    """ Return the codes of the concepts that the students of each section were assessed in,
    {section id: set} """
    found = collections.defaultdict(set)
    for name, code, concept in db.session.execute(db.select(ConceptAssessment.course,
            ConceptAssessment.section_code, ConceptAssessment.concept_code).where(
            ConceptAssessment.course.in_({ section.course_name for section in sections }))
            .distinct()):
        found[name, code].add(concept)
    return { section.id: found[section.course_name, section_code(section)]
        for section in sections }

def names_of(section: CourseSection) -> dict:
    """ Return the names of the concepts that the course of the section assesses, {code: name} """
    course = CourseController.section_course(section)
    # Without the version of its repo, nobody can tell what it assesses
    return { code: course.concept_map.name(code, str(get_locale()))
        for code in course.concept_map.concepts } if course else {}
