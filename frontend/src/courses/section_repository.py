""" The repo whose course a section shows (#176), which its professors, or who coordinates its
course, choose in its settings (courses/section_form.py) among their own ones that have the course,
by its code, or none: its students have no contents nor concepts, but its professors grade the tasks
that they add to its assessment scheme. The grades of the students are kept by the name of the
course and the code of the section, so the ones of what another repo does not have stay stored, and
count again if the previous repo comes back. See "Repository of a section" in design/readme.adoc """
import typing

import flask
from flask import current_app as app
from flask_babel import get_locale, gettext, ngettext

import vyg
from courses.assessment_form import course_counts
from courses.concept_assessment import ConceptAssessment
from courses.course_contents import list_materials
from courses.course_controller import CourseController
from courses.course_section import (CourseSection, section_code, section_numbers,
    taken_numbers)
from courses.material_dates import material_label
from courses.material_points import drafts_of, language_conflicts_of, problem_values
from courses.repo_course import RepoCourse, reported_names
from courses.scheme_owner import applied_scheme
from courses.section_grade import default_weights
from courses.section_roster import has_student_work
from courses.section_team import SHARED_FIELDS, SectionTeam
from db import db
from degrees.plan_course import bare_code
from pages.page_changes import section_changes
from repos.git_repo import GitError
from syllabi.section_syllabus import take_syllabus
from users import Progress, User

def available_courses(section: CourseSection, user_id: int) -> list:
    """ Return the courses of the repos that the professor of the given id may choose for the
    section (RepoCourse): the ones of their own repos with the code of its course, however they
    write it, e.g. CI0112 for CI-0112, the ones with its name first, and before them the one that
    it shows now, if it is of somebody else """
    codes = { bare_code(section.course_name), bare_code(section.offered_course.code) }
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

def repo_error(sections: list, course: RepoCourse | None) -> str | None:
    """ Return why the given sections, which show another repo, cannot show the course, or None if
    they can, and then a pull does not delete the course until the request ends (sync_courses()) """
    if course is None or not sections:
        return None
    if db.session.scalar(db.select(RepoCourse.id).filter_by(id=course.id, hidden=False)
            .with_for_update(read=True)) is None:
        return gettext('The repository does not have this course anymore. Choose another one.')
    renamed = [section for section in sections if section.course_name != course.name
        and has_student_work(section)]
    if renamed:
        return ngettext('This repository names the course %(name)s, and section %(numbers)s has or'
            ' had students, whose work is stored with the name %(old)s. Choose a repository that'
            ' uses that name.', 'This repository names the course %(name)s, and sections'
            ' %(numbers)s have or had students, whose work is stored with the name %(old)s. Choose'
            ' a repository that uses that name.', len(renamed), name=course.name,
            numbers=section_numbers(renamed), old=renamed[0].course_name)
    if any(taken_numbers(course.name, section, [section.number]) for section in sections
            if section.course_name != course.name):
        return name_error(course, sections[0].course_name)
    return None

def name_error(course: RepoCourse, old_name: str) -> str:
    """ Return the error of a repo whose name of the course, unlike the old one, gives a section the
    code of another one, e.g. of another institution """
    return gettext('This repository names the course %(name)s, which has another section with the'
        ' same number in the same year, term, and campus code. Choose a repository that uses the'
        ' name %(old)s.', name=course.name, old=old_name)

def first_weights(course: RepoCourse, section: CourseSection) -> tuple:
    """ Return the weights that the assessment scheme of the section starts with when it shows the
    course (default_weights()). Nobody assesses the concepts of a section without professors, so
    only its exercises weigh """
    if section.is_self_taught:
        return default_weights(has_concepts=False)
    version = CourseController.load_course(course, shown_in=section)
    return default_weights(bool(version and course_counts(version)['concepts']))

def show_repo(section: CourseSection, course: RepoCourse | None, commit: str | None):
    """ Make the section show the course of a repo in the given commit, or no repo. If its own
    assessment scheme weighs nothing yet, it takes the default weights of the course """
    section.course, section.commit = course, commit
    # A new section has no id yet
    if course is not None and section.assessment_scheme.owner_section is section:
        section.assessment_scheme.weigh_catalog(first_weights(course, section))

class RepoChanges(typing.NamedTuple):
    """ What the students of a section would lose with another repo """
    # The changes of the pages that they answered (section_changes()), or None if the versions
    # cannot be compared
    pages: list | None
    # The labels of the problems, pages, and concepts with grades that the new repo does not have
    lost: list

def repo_changes(section: CourseSection, new: vyg.Course | None) -> RepoChanges | None:
    """ Return what the course of another repo, or the one without a repo, would change for the
    students of the section, which is not changed, or None if there is nothing to confirm """
    graded, assessed = graded_names(section)
    old = CourseController.section_course(section)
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

def join_team(section: CourseSection):
    """ Give a new section, not stored yet, the settings that the sections of its course
    share in the term, if somebody coordinates it and configured another one, their repo, if its
    owner shares it, their assessment, if the coordinator applied it, and their letter to the
    students, if they wrote it. They only confirm the period of the new one, which may start later
    than the others """
    team = SectionTeam(section)
    others = [other for other in team.sections if other != section]
    section.assessment_scheme = applied_scheme(others) or section.assessment_scheme
    section.modality = section.first_modality()
    take_syllabus(section, others)
    if (model := configured_section(others)) is not None:
        take_settings(section, team, model)

def configured_section(sections: list) -> CourseSection | None:
    """ Return the section whose settings another one of the team of the given sections takes, or
    None if nobody configured any """
    return next((section for section in sections if section.configured), None)

def taken_version(section: CourseSection, team: SectionTeam, model: CourseSection) -> tuple:
    """ Return the course of a repo and the commit that the section shows once it takes the
    settings of another one of the team: the ones of that one, if it has a repo that its owner
    shares, or else its own ones """
    shown = section if model.course is None or not team.shares(model.course) else model
    return shown.course, shown.commit

def take_settings(section: CourseSection, team: SectionTeam, model: CourseSection):
    """ Give the section the settings that the ones of the team share, and their repo
    (taken_version()), from one that somebody configured """
    for name in SHARED_FIELDS:
        setattr(section, name, getattr(model, name))
    course, commit = taken_version(section, team, model)
    if (course, commit) != (section.course, section.commit):
        show_repo(section, course, commit)

def suggest_modality(section: CourseSection):
    """ Give a stored section the modality that it starts with, after the unit changed
    its professors, unless somebody configured it or a section of its team, which share it """
    # The caller commits the changes of the section, and handles their errors
    with db.session.no_autoflush:
        if not any(other.configured for other in (section, *SectionTeam(section).sections)):
            section.modality = section.first_modality()

# Versions of the repo -----------------------------------------------------------------------------

def prepare_version(repo_course: RepoCourse, commit: str) -> bool:
    """ Keep the commit in the clone of the repo of the course (CourseRepo.keep_commit()), so the
    students of the sections that will show it see it even after a pull that drops it. Return
    False, with a message, if it could not be done """
    try:
        repo_course.repo.clone().keep_commit(commit)
        return True
    except (GitError, ValueError):
        app.logger.exception('could not keep the commit %s of %s', commit, repo_course.name)
        flask.flash(gettext('The version of the course could not be prepared. Pull the'
            ' repository and try again.'), 'error')
        return False

def release_version(repo_course: RepoCourse | None, commit: str | None):
    """ Release the commit that a section showed, if it had a repo, and no other section of the
    repo shows it anymore, so a pull may drop it (CourseRepo.release_commit()). A failure is
    logged, and the clone keeps the commit """
    if repo_course is None or CourseSection.shows_commit(repo_course.repo_id, commit):
        return
    try:
        repo_course.repo.clone().release_commit(commit)
    except (GitError, ValueError):
        app.logger.exception('could not release the commit %s of %s', commit, repo_course.name)

def tell_drafts(repo_course: RepoCourse):
    """ Tell the professor the problems of the last version of the course that are drafts, and
    the ones whose languages are not the ones of the course, up to MAX_REPORTED_NAMES of each,
    after a section takes that version: its students do not see them. The other professors, who
    do not own the repo, do not see them either """
    course = (CourseController.load_course(repo_course)
        if repo_course.owned_by(User.logged_id()) else None)
    if course is None:
        return
    values = problem_values(course)
    conflicts = language_conflicts_of(values)
    drafts = drafts_of(values) - conflicts
    # In the order of the course page
    names = [name for name in values if name in drafts]
    if names:
        flask.flash(ngettext('This version of %(name)s has a problem that is a draft, which the'
            ' students do not see: %(problems)s.', 'This version of %(name)s has %(num)s'
            ' problems that are drafts, which the students do not see: %(problems)s.',
            len(names), name=repo_course.name, problems=reported_names(names)), 'warning')
    names = [name for name in values if name in conflicts]
    if names:
        flask.flash(ngettext('This version of %(name)s has a problem without languages in'
            ' common with the course, which the students do not see: %(problems)s.', 'This'
            ' version of %(name)s has %(num)s problems without languages in common with the'
            ' course, which the students do not see: %(problems)s.',
            len(names), name=repo_course.name, problems=reported_names(names)), 'warning')
