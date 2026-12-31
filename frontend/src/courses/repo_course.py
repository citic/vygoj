""" Courses of the professor repos in the database. A course is in version control: its contents are
in the clone of a professor repo (repos/professor_repo.py). The database has a row for each course
found in the configuration file of a repo, with the repo that has it and its state, and the
professor shows it in one or more sections of theirs (groups, courses/course_section.py):

- Prepared: found in the configuration file of the main branch of its repo by its last clone or
  pull. Only the professor who owns the repo sees it in the home page, enters it to review it,
  and chooses it in the settings of the sections of the course that the units assign to them.
- Hidden: a course that is not in the configuration file of its repo anymore, but has sections.
  Its sections keep showing the commit that they had, until a pull finds it again.

Several repos may have a course of the same name (#176), e.g. the ones of the professors who
coordinate it in different terms: they are the same course for its students, because routes
(/course/<name>), progress, and student repos identify courses by name. Two sections of a name
never share their code, whatever repo they show (CourseSection), so the work of their students never
mixes. See "A course in several repositories" in design/readme.adoc """

import collections
import datetime
import os

from sqlalchemy.orm import joinedload

import vyg
from content.media_urls import MAX_MEDIA_URL_LENGTH, join_media_url
from courses.concept_map import (LANGUAGE_PATTERN, MAX_LANGUAGES, CourseName,
    load_concept_map)
from db import db
from problems.problem_config import (ENTRY_FIELDS, check_defaults, check_entry_fields,
    check_languages, entry_label)
from repos.git_repo import user_folder
from repos.professor_repo import ProfessorRepo
from repos.student_repo import NAME_PATTERN

# Names that a message tells, and courses that a pull reports, so a repo with many of them cannot
# make a large state of its job
MAX_REPORTED_NAMES = 20

# Fields of the entry of a course with the courses that it requires, by their keys in the catalog:
# the ones that students pass before it, and the ones that they take before it or with it. Both
# make their concepts known in the course
REQUISITE_FIELDS = ('prerequisites', 'corequisites')
# Most courses that a course requires, directly or through others, whose concept maps are linked
# with its own, so a catalog with many courses does not take the time or the memory of a worker
MAX_REQUISITES = 32

def reported_names(names: list) -> str:
    """ Return the names for a message, up to MAX_REPORTED_NAMES """
    return ', '.join(names[:MAX_REPORTED_NAMES]) + ', …' * (len(names) > MAX_REPORTED_NAMES)

def now() -> datetime.datetime:
    """ Return the current time in UTC """
    return datetime.datetime.now(datetime.timezone.utc)

def is_course_name(name) -> bool:
    """ Return whether the value, e.g. of a URL, may be the name of a course """
    return isinstance(name, str) and NAME_PATTERN.fullmatch(name) is not None

class RepoCourse(db.Model):
    """ A course of the main branch of a professor repo, which the professor shows in sections """
    __tablename__ = 'repo_courses'
    __table_args__ = (db.UniqueConstraint('repo_id', 'name'),)
    id = db.Column(db.Integer, primary_key=True)
    # Name of the course in vygoj.json, e.g. 'CI0112'. It never changes: another name is another
    # course. The sections copy it (course_name of CourseSection)
    name = db.Column(db.String(64), nullable=False, index=True)
    # The repo that has the course. Deleting the repo (or its user) deletes the course, after its
    # sections lose it (admin.py)
    repo_id = db.Column(db.Integer, db.ForeignKey('professor_repos.id', ondelete='CASCADE'),
        nullable=False)
    # Commit of the clone when the course was last found, so the workers of gunicorn notice that a
    # pull changed it and load it again. The sections that choose the course show this commit
    commit = db.Column(db.String(64), nullable=False)
    # A course with sections that its repo does not have anymore
    hidden = db.Column(db.Boolean, nullable=False, default=False)
    repo = db.relationship('ProfessorRepo')
    # A course is not deleted while a section shows it (CourseSection.course_id)
    sections = db.relationship('CourseSection', back_populates='course', passive_deletes=True)

    @staticmethod
    def named(name: str) -> list:
        """ Return the courses of the given name, one for each repo that has it, also the hidden
        ones, the last one that a pull found for the first time first """
        if not is_course_name(name):
            return []
        return db.session.scalars(db.select(RepoCourse)
            .options(joinedload(RepoCourse.repo).joinedload(ProfessorRepo.user))
            .filter_by(name=name).order_by(RepoCourse.id.desc())).all()

    @staticmethod
    def of_version(course: vyg.Course) -> 'RepoCourse | None':
        """ Return the row of a loaded course (CourseController.load_course()), in the repo of its
        version, or None if it was deleted meanwhile """
        return next((repo_course for repo_course in RepoCourse.named(course.name)
            if repo_course.repo_path() == course.repo), None)

    @staticmethod
    def repeated_names(names) -> set:
        """ Return the names of the given ones that several repos have, whose links tell which of
        them they open (version_args() of courses/course_section.py) """
        return set(db.session.scalars(db.select(RepoCourse.name).where(RepoCourse.name.in_(names))
            .group_by(RepoCourse.name).having(db.func.count() > 1)))

    @staticmethod
    def prepared_by(user_id: int) -> list:
        """ Return the visible courses of the repos of the user, by name, and the last one that a
        pull found first """
        return db.session.scalars(db.select(RepoCourse).join(ProfessorRepo)
            .where(ProfessorRepo.user_id == user_id, RepoCourse.hidden.is_(False))
            .order_by(RepoCourse.name, RepoCourse.id.desc())).all()

    @staticmethod
    def all_courses() -> list:
        """ Return every course, also the hidden ones, by name """
        return db.session.scalars(db.select(RepoCourse).order_by(RepoCourse.name,
            RepoCourse.id)).all()

    def repo_path(self) -> str:
        """ Return the repo of the course as its loaded versions tell it (vyg.Course.repo):
        <folder of the user>/<folder of the repo>, e.g. jhc/pexercises """
        folder = os.path.basename(user_folder(self.repo.user.username))
        return f'{folder}/{self.repo.folder}'

    def owned_by(self, user_id: int) -> bool:
        """ True if the course is in a repo of the user """
        return self.repo.user_id == user_id

def check_media_url(entry: dict, media_url: str) -> list:
    """ Replace the media_url of the entry of a course, section, problem, or page of the catalog
    with its whole address: a relative one is joined to the given one, of the material that contains
    the entry, or '' without it. Remove one that is not valid, or relative without an address to
    join it to, so the material takes the one of its parent. Return its warnings as (code,
    parameters), one at most """
    if 'media_url' not in entry:
        return []
    params = {'material': entry_label(entry)}
    try:
        url = join_media_url(media_url, entry.pop('media_url'))
    except ValueError:
        return [('invalid_media_url', {**params, 'size': MAX_MEDIA_URL_LENGTH})]
    if not url:
        return [('relative_media_url', params)]
    entry['media_url'] = url
    return []

def check_course_defaults(contents: dict) -> list:
    """ Check the fields that the entries of a course of the catalog and of its sections set for
    the problems inside them (check_defaults() of problems/problem_config.py), the time unit and
    duration of the course, the dates of its materials, the weights of its problems and pages, and
    the status of its problems (check_entry_fields()), the languages of the course, its sections,
    and its problems (check_languages()), and the media_url of all of them (check_media_url()),
    removing the invalid ones from the entries. Return their warnings as (path, code, parameters),
    where path has the positions of the entry in the contents of the entries that have it, e.g.
    (0, 2) for the third entry of the first section of the course """
    warnings = []
    # Walked without recursion, so a deep catalog never runs out of stack. Each entry goes after the
    # one that contains it, with its media_url
    pending = [((), contents, '')]
    while pending:
        path, entry, media_url = pending.pop()
        if not isinstance(entry, dict):
            continue
        warnings += [(path, code, params) for code, params in check_media_url(entry, media_url)]
        media_url = entry.get('media_url', media_url)
        # The type of a disabled material starts with _. The root is a course, whatever it says
        material_type = str(entry.get('type')).removeprefix('_') if path else 'course'
        if material_type in ('course', 'section'):
            warnings += [(path, code, params) for code, params in check_defaults(entry)]
        if material_type in ENTRY_FIELDS:
            # The course goes before its materials, so its time_unit is already checked for them
            warnings += [(path, code, params) for code, params
                in check_entry_fields(entry, material_type, contents.get('time_unit'))]
        if material_type in ('course', 'section', 'problem'):
            warnings += [(path, code, params) for code, params in check_languages(entry)]
        children = entry.get('contents')
        if isinstance(children, list):
            pending += [(path + (index,), child, media_url)
                for index, child in enumerate(children)]
    return warnings

def add_warnings(course: vyg.Course, warnings: list):
    """ Add the warnings of check_course_defaults() to the materials of their entries, which the
    loaders add to the problems and pages inside them (add_catalog_warnings()) """
    for path, code, params in warnings:
        material = course
        # Material.load() makes a material of each entry of the contents, in their order
        for index in path:
            material = material.contents[index]
        material.add_warning(code, params)

def read_locales(value, course: vyg.Course) -> list:
    """ Return the locales of the entry of a course in the catalog (an unchecked value): the
    natural languages of its texts, up to MAX_LANGUAGES different codes of ISO 639-1, the main one
    first, e.g. ['es', 'en'], or an empty list without them. A value that is not such a list is
    ignored with a warning for the professor """
    if value is None:
        return []
    if (isinstance(value, list) and 0 < len(value) <= MAX_LANGUAGES
            and all(isinstance(code, str) and LANGUAGE_PATTERN.fullmatch(code) for code in value)
            and len(set(value)) == len(value)):
        return list(value)
    course.add_warning('invalid_locales', {'count': MAX_LANGUAGES})
    return []

def find_requisites(key: str, catalog: dict, courses: dict) -> list:
    """ Return the keys of the courses that the one of the given key requires, directly or through
    others, among the given ones ({key: vyg.Course}): the nearest ones first, once each, so courses
    may require each other, and never itself. The course gets a warning for the professor for each
    key of its own that is not another of those courses, and one if it requires more than
    MAX_REQUISITES courses, without the rest """
    course = courses[key]
    for field in REQUISITE_FIELDS:
        for other in catalog[key].get(field, []):
            if other == key or other not in courses:
                course.add_warning('unknown_requisite', {'field': field, 'course': other})
    # A dictionary keeps the order of its keys
    found, pending = {key: None}, collections.deque([key])
    while pending:
        entry = catalog[pending.popleft()]
        for other in [other for field in REQUISITE_FIELDS for other in entry.get(field, [])]:
            if other not in courses or other in found:
                continue
            if len(found) > MAX_REQUISITES:
                course.add_warning('too_many_requisites', {'count': MAX_REQUISITES})
                return list(found)[1:]
            found[other] = None
            pending.append(other)
    return list(found)[1:]

def link_concept_map(key: str, catalog: dict, courses: dict):
    """ Link the concept map of the course of the given key, already read as the ones of the other
    given courses ({key: vyg.Course}), with the ones of the courses that it requires, and add its
    warnings to the course, so its problems show them """
    course = courses[key]
    requisites = [courses[other].concept_map for other in find_requisites(key, catalog, courses)]
    course.concept_map.link(requisites, catalog[key].get('reassess_weight', 1))
    for code, params in course.concept_map.warnings:
        course.add_warning(code, params)

def parse_course(key: str, contents: dict, folder: str) -> vyg.Course:
    """ Return the course of an entry of the catalog of a repo, by its key, with the files in the
    folder. The fields that the entries of the course and its sections set for their problems and
    pages are checked first, and the invalid ones are removed from the entries, with a warning for
    the professor in the materials inside them, and so are the locales of the course
    (read_locales()) and its concept map (courses/concept_map.py), whose texts are in those
    locales. The map is read, but not linked yet with the ones of other courses
    (link_concept_map()). Raise an exception if the contents are not a valid tree of materials """
    warnings = check_course_defaults(contents)
    course = vyg.Course(contents, folder)
    add_warnings(course, warnings)
    course.locales = read_locales(contents.get('locales'), course)
    course.concept_map = load_concept_map(contents.get('concept_map'), course.locales)
    course.concept_map.course = CourseName(course.name, course.title, str(key))
    return course

def parse_courses(catalog: dict, folder: str, linked: str = None) -> tuple:
    """ Return the valid courses of the catalog of a repo (the object of its configuration file),
    with the files in the folder, as {name: vyg.Course}, and the number of courses that are not
    valid: their contents are not a valid tree of materials (parse_course()), or their names are
    not valid or repeated. Only the concept map of the course of the linked name, if any, is linked
    with the ones of the courses that it requires, which may be later in the catalog: a linked map
    takes memory for the concepts of all of them, and a catalog may have thousands of courses. The
    maps of the other courses know no concepts, so do not show those courses """
    courses, names, invalid = {}, set(), 0
    for key, contents in catalog.items():
        try:
            course = parse_course(key, contents, folder)
        # Repos are written by professors, so any error of their contents skips the course, never
        # the others nor the job
        except Exception: # pylint: disable=broad-exception-caught
            invalid += 1
            continue
        if (not isinstance(course.name, str) or not NAME_PATTERN.fullmatch(course.name)
                or course.name in names):
            invalid += 1
            continue
        names.add(course.name)
        courses[key] = course
    for key, course in courses.items():
        if course.name == linked:
            link_concept_map(key, catalog, courses)
    return { course.name: course for course in courses.values() }, invalid

def sync_courses(repo: ProfessorRepo, names: list, commit: str):
    """ Make the courses of the repo be the ones of the given names, found in its commit: new
    courses are prepared, the others get the commit, and the missing ones are deleted, or hidden if
    they have sections. The courses of other repos with the same names do not change """
    courses = { course.name: course for course in db.session.scalars(
        db.select(RepoCourse).filter_by(repo_id=repo.id)) }
    for name in names:
        course = courses.get(name)
        if course is None:
            db.session.add(RepoCourse(name=name, repo_id=repo.id, commit=commit))
        else:
            course.commit, course.hidden = commit, False
    for name, course in courses.items():
        if name not in names:
            # A section that chooses the course meanwhile (repo_error() of section_repository.py)
            # ends first, or finds that the repo does not have it: a course with sections is not
            # deleted
            db.session.refresh(course, with_for_update=True)
            if course.sections:
                course.hidden = True
            else:
                db.session.delete(course)
    db.session.commit()
