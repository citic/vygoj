""" The repo whose course a section shows (#176), which its professors choose in the Settings tab of
its page (courses/section_controller.py) among their own ones that have the course, by its code. A
section of an offer may have none: its students have no contents nor concepts, but its professors
grade the tasks that they add to its assessment scheme. The grades of the students are kept by the
name of the course and the code of the section, so the ones of what another repo does not have stay
stored, and count again if the previous repo comes back. See "Repository of a section" in
design/readme.adoc """
import typing

from flask_babel import get_locale, gettext

import vyg
from courses.assessment_form import course_counts
from courses.concept_assessment import ConceptAssessment
from courses.course_contents import list_materials
from courses.course_controller import CourseController, empty_course
from courses.course_section import MAX_SECTIONS_PER_COURSE, CourseSection, section_code
from courses.material_dates import material_label
from courses.repo_course import RepoCourse
from courses.section_grade import default_weights
from courses.section_roster import has_student_work
from db import db
from degrees.plan_course import bare_code
from pages.page_changes import section_changes
from users import Progress

def available_courses(section: CourseSection, user_id: int) -> list:
    """ Return the courses of the repos that the professor of the given id may choose for the
    section (RepoCourse): the ones of their own repos with the code of its course, however they
    write it, e.g. CI0112 for CI-0112, the ones with its name first, and before them the one that
    it shows now, if it is of somebody else """
    codes = { bare_code(section.course_name) }
    if section.offered_course is not None:
        codes.add(bare_code(section.offered_course.code))
    courses = sorted((course for course in RepoCourse.prepared_by(user_id)
        if bare_code(course.name) in codes), key=lambda course: course.name != section.course_name)
    if section.course is not None and section.course not in courses:
        courses.insert(0, section.course)
    return courses

def repo_label(section: CourseSection, course: RepoCourse) -> str:
    """ Return the text of the repo of the course in the list, e.g. jhc/pexercises, with the name
    of the course if the section has another one """
    return course.repo_path() if course.name == section.course_name \
        else f'{course.repo_path()} ({course.name})'

def repo_error(section: CourseSection, course: RepoCourse | None) -> str | None:
    """ Return why the section cannot show the course of another repo, or None if it can, and then a
    pull does not delete the course until the request ends (sync_courses()) """
    if course is None or course == section.course:
        return None
    if db.session.scalar(db.select(RepoCourse.id).filter_by(id=course.id, hidden=False)
            .with_for_update(read=True)) is None:
        return gettext('The repository does not have this course anymore. Choose another one.')
    if CourseSection.count(course.id) >= MAX_SECTIONS_PER_COURSE:
        return gettext('The course %(name)s has too many sections.', name=course.name)
    if course.name != section.course_name and has_student_work(section):
        return gettext('This repository names the course %(name)s, and the section has or had'
            ' students, whose work is stored with the name %(old)s. Choose a repository that uses'
            ' that name.', name=course.name, old=section.course_name)
    return None

def last_version(section: CourseSection, course: RepoCourse | None) -> vyg.Course | None:
    """ Return the course that the section would show with the last pull of another repo, None if it
    cannot be loaded, or the one that it would show without a repo """
    return empty_course(section) if course is None else CourseController.load_course(course)

def first_weights(course: RepoCourse) -> tuple:
    """ Return the weights that the assessment scheme of a section starts with when it shows the
    course (default_weights()) """
    version = CourseController.load_course(course)
    return default_weights(bool(version and course_counts(version)['concepts']))

def show_repo(section: CourseSection, course: RepoCourse | None):
    """ Make the section show the course of a repo, in its last pull, or no repo. If its own
    assessment scheme weighs nothing yet, it takes the default weights of the course """
    section.course = course
    section.commit = course and course.commit
    if course is not None and section.assessment_scheme.owner_section_id == section.id:
        section.assessment_scheme.weigh_catalog(first_weights(course))

class RepoChanges(typing.NamedTuple):
    """ What the students of a section would lose with another repo """
    # The changes of the pages that they answered (section_changes()), or None if the versions
    # cannot be compared
    pages: list | None
    # The labels of the problems, pages, and concepts with grades that the new repo does not have
    lost: list

def repo_changes(section: CourseSection, course: RepoCourse | None) -> RepoChanges | None:
    """ Return what the course of another repo, or none, would change for the students of the
    section, which is not changed, or None if its professor has nothing to confirm """
    if course == section.course:
        return None
    graded, assessed = graded_names(section)
    old, new = CourseController.section_course(section), last_version(section, course)
    if old is None or new is None:
        return RepoChanges(None, []) if graded or assessed else None
    lost = [material_label(number, material) for number, material in list_materials(old.contents)
        if material.name in graded and new.find_symbol(material.name) is None]
    if old.concept_map:
        kept = new.concept_map.concepts if new.concept_map else {}
        lost += [old.concept_map.name(code, str(get_locale())) for code
            in old.concept_map.concepts if code in assessed and code not in kept]
    pages = section_changes(section, new)
    return RepoChanges(pages, lost) if lost or pages != [] else None

def graded_names(section: CourseSection) -> tuple:
    """ Return the names of the problems and pages with grades in the section, and the codes of its
    assessed concepts, as sets """
    key = { 'course': section.course_name, 'section_code': section_code(section) }
    return tuple(set(db.session.scalars(db.select(column).filter_by(**key).distinct()))
        for column in (Progress.evaluation, ConceptAssessment.concept_code))
