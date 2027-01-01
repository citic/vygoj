""" Where and when a version of a course of the repos of the professors is taught: the course of the
institution (InstitutionCourse) that it is, and the date whose outline and study plan give it its
concepts and its requisites (outlines/linked_map.py). Two sections may show the same commit of a
repo with other concepts, because the outline changed between their terms, so the cache of courses
(CourseController.load_course()) keeps a version for each place. See "Concepts of the outlines" in
design/readme.adoc """
import datetime
import typing

import flask

from courses.course_section import CourseSection
from courses.offered_section import SectionProfessor
from courses.repo_course import RepoCourse
from courses.section_calendar import today
from db import db
from degrees.plan_course import InstitutionCourse
from outlines.course_outline import term_day
from repos.professor_repo import ProfessorRepo
from units.academic_unit import AcademicUnit
from units.unit_professor import own_units

class CoursePlace(typing.NamedTuple):
    """ The place of a version of a course """
    # The id of the InstitutionCourse, or None if VygOJ does not know which one it is
    course_id: int | None = None
    # The day when its term starts, or today in a section without term
    date: datetime.date | None = None
    # The guid of the last change of the study plans and outlines of the institution
    # (curriculum_guid of AcademicUnit), so no worker keeps the concepts of before
    curriculum_guid: str | None = None

def make_place(course_id: int, date: datetime.date, institution_id: int) -> CoursePlace:
    """ Return the place of the course of the institution on the date """
    # The session of the request keeps the institution, so its sections share the query
    institution = db.session.get(AcademicUnit, institution_id)
    return CoursePlace(course_id, date, institution.curriculum_guid)

def section_place(section: CourseSection) -> CoursePlace:
    """ Return the place of the section: its course in its term """
    return make_place(section.offered_course_id, term_day(section.year, section.term),
        section.institution_id)

def repo_place(repo_course: RepoCourse) -> CoursePlace:
    """ Return the place of the last version of a course of a repo, which its owner prepares
    (owner_places()), without a course of an institution if it is in none of theirs """
    # The home page shows many courses of an owner, whose places come together
    places = flask.g.setdefault('repo_places', {})
    owner_id = repo_course.repo.user_id
    if owner_id not in places:
        places[owner_id] = owner_places(owner_id)
    return places[owner_id].get(repo_course.name, CoursePlace())

def owner_places(user_id: int) -> dict:
    """ Return the places of the courses of the repos of the user, {name: CoursePlace}: the one of
    the last section that they teach, or that shows their repo, from today on, because they prepare
    it for the next term, or else the course of the same code in the institutions where they work """
    names = set(db.session.scalars(db.select(RepoCourse.name).join(ProfessorRepo)
        .where(ProfessorRepo.user_id == user_id)))
    own_repos = db.select(RepoCourse.id).join(ProfessorRepo).where(
        ProfessorRepo.user_id == user_id)
    sections = db.session.execute(db.select(CourseSection.course_name,
        CourseSection.offered_course_id, CourseSection.institution_id, CourseSection.year,
        CourseSection.term).where(CourseSection.course_name.in_(names),
            CourseSection.shown_condition(), db.or_(CourseSection.course_id.in_(own_repos),
                CourseSection.professor_links.any(SectionProfessor.user_id == user_id)))
        .distinct()).all()
    last = {}
    for name, course_id, institution_id, year, term in sections:
        # The id chooses always the same one of two courses of the same term
        candidate = (term_day(year, term), course_id, institution_id)
        last[name] = max(last.get(name, candidate), candidate)
    places = { name: make_place(course_id, max(date, today()), institution_id)
        for name, (date, course_id, institution_id) in last.items() }
    return { **(unit_places(user_id, names - places.keys()) if names - places.keys() else {}),
        **places }

def unit_places(user_id: int, names: set) -> dict:
    """ Return the places of the courses of the given names, today, in the institutions of the units
    where the user works, {name: CoursePlace}, the one of their base unit first """
    institution_ids = list(dict.fromkeys(place.unit.institution().id
        for place in own_units(user_id)))
    places = {}
    for institution_id in institution_ids:
        for course in db.session.scalars(db.select(InstitutionCourse).where(
                InstitutionCourse.institution_id == institution_id, db.func.upper(
                db.func.regexp_replace(InstitutionCourse.code, '[^A-Za-z0-9]', '', 'g'))
                .in_(names))):
            places.setdefault(course.section_name(), make_place(course.id, today(),
                institution_id))
    return places
