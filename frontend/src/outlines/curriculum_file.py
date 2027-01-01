""" The file with the curriculum of a study plan: the courses of the plan, with their places in it,
and their outlines, e.g. in YAML:

    plan: "420705"                            # the code of the plan
    locales: [es, en]                         # of the texts of the outlines, the main one first
    courses:
      - {code: CI-0112, name: Programación I, credits: 4, term: 1}
      - include: curriculum/ci0113.yaml       # a course in a file of its own

A course has the fields of PLAN_FIELDS, the columns of the table of degrees/plan_import.py, and the
ones of its outline (outlines/outline_content.py), whose concept_map may be an include too. They are
a list, since the slots of a plan, e.g. OPT-, are several times in it.

It is curriculum.yaml or curriculum.json (CURRICULUM_FILES) in the root of a repo of who manages the
unit, which may have courses for the judge too (courses/course_config.py), or a single file that
they send, without includes. The file is untrusted, as every configuration file (config_file.py),
and its includes have the limits of config_includes.py. What is not valid is an error for the user,
who corrects the file and loads it again. See "Curriculum file" in design/readme.adoc """
import dataclasses
import json

from flask_babel import gettext

import vyg
from config_file import CURRICULUM_FILES, ConfigError, ConfigFile, parse
from config_includes import ConfigIncludes, is_include
from content.material_warnings import INCLUDE_TEXTS
from courses.concept_map import MAX_LANGUAGES, check_locales
from degrees.plan_course import MAX_PLAN_COURSES
from forms import clean_line
from outlines.outline_content import OUTLINE_FIELDS
from repos.git_tree import GitTree

# Fields of the file, of the place of a course in the plan, and the ones for the authors, which the
# judge ignores
FILE_FIELDS = ('plan', 'locales', 'courses')
PLAN_FIELDS = ('code', 'name', 'credits', 'term', 'unit', 'requisites', 'corequisites', 'emphases')
NOTE_FIELDS = ('notes', 'todo')
# Most files that it includes: one per course, and one per concept map
MAX_INCLUDES = 2 * MAX_PLAN_COURSES
# Most characters of a value of the file in an error
MAX_SHOWN_LENGTH = 120
# The includes of a file that the user sends, which has no repo
NO_REPO = 'no_repo'

class CurriculumError(ValueError):
    """ A file of a curriculum that cannot be loaded. Its message is for the user """

@dataclasses.dataclass
class CourseEntry:
    """ A course of the file """
    # The place of the course in the list, from 1, or the path of its file, for its errors
    place: str
    # Its fields, or the ones that could be read
    data: dict
    # Why it cannot be loaded, texts for the user
    errors: list = dataclasses.field(default_factory=list)

    @property
    def code(self) -> str:
        """ The code of the course, or an empty text if it is not valid """
        code = self.data.get('code')
        return clean_line(code) if isinstance(code, str) else ''

    def values(self) -> dict:
        """ Return the fields of PLAN_FIELDS that the course has, as the texts of the table of
        degrees/plan_import.py. The ones that are not become errors """
        values = {}
        for field in PLAN_FIELDS:
            if field not in self.data:
                continue
            value = self.data[field]
            if field == 'emphases' and isinstance(value, list) \
                    and all(isinstance(name, str) for name in value):
                value = ';'.join(value)
            if value is None:
                value = ''
            if isinstance(value, bool) or not isinstance(value, (str, int)):
                self.errors.append(gettext('the field %(field)s is not valid', field=field))
                continue
            values[field] = clean_line(str(value))
        return values

class CurriculumFile(ConfigFile):
    """ The file of a curriculum, in the root of a repo, or sent by the user """
    FILENAMES = CURRICULUM_FILES

    def __init__(self, tree: GitTree | None = None):
        """ tree has the files of the commit of the repo, or is None for a file of the user """
        super().__init__(tree)
        # The code of its plan, the languages of its texts, and its courses, CourseEntry[]
        self.plan_code, self.locales, self.courses = '', [], []

    @staticmethod
    def of_tree(tree: GitTree) -> 'CurriculumFile':
        """ Return the file of the root of the commit of a repo. Raise CurriculumError if it has
        none, or it cannot be used """
        try:
            found = CurriculumFile(tree).load('')
        except ConfigError as error:
            raise CurriculumError(config_error_text(error)) from error
        if found is None:
            raise CurriculumError(gettext('The root of the repository has none of these files:'
                ' %(names)s.', names=', '.join(CURRICULUM_FILES)))
        return found

    @staticmethod
    def of_text(text: str) -> 'CurriculumFile':
        """ Return the file of the text that the user sent, in YAML, which JSON is too. Raise
        CurriculumError if it cannot be used """
        curriculum = CurriculumFile()
        curriculum.filename = CURRICULUM_FILES[-1]
        try:
            return curriculum.interpret(parse(text, curriculum.filename))
        except ConfigError as error:
            raise CurriculumError(config_error_text(error)) from error

    def interpret(self, data: dict) -> 'CurriculumFile':
        """ Read the object of the file, and return the file. Raise CurriculumError if it is not a
        curriculum """
        if unknown := [field for field in data if field not in FILE_FIELDS + NOTE_FIELDS]:
            raise CurriculumError(gettext('The file has the field %(field)s, but a curriculum has'
                ' plan, locales, and courses.', field=unknown[0][:MAX_SHOWN_LENGTH]))
        plan = data.get('plan')
        # A code of only digits without quotes is a number in YAML
        if isinstance(plan, bool) or not isinstance(plan, (str, int)) or not str(plan).strip():
            raise CurriculumError(gettext('The file does not tell the code of its study plan, e.g.'
                ' plan: "420705".'))
        # What cannot be written in the page of its error is not the code of a plan either
        self.plan_code = clean_line(str(plan).encode(errors='replace').decode())
        if data.get('locales') is not None:
            try:
                self.locales = check_locales(data['locales'])
            except ValueError as error:
                raise CurriculumError(gettext('The locales of the file must be a list of up to'
                    ' %(count)d different languages, by their codes of two letters, e.g. [es, en].',
                    count=MAX_LANGUAGES)) from error
        courses = data.get('courses')
        if not isinstance(courses, list) or not courses:
            raise CurriculumError(gettext('The file has no courses.'))
        if len(courses) > MAX_PLAN_COURSES:
            raise CurriculumError(gettext('A study plan has at most %(count)d courses.',
                count=MAX_PLAN_COURSES))
        self.read_courses(courses)
        return self

    def read_courses(self, courses: list):
        """ Read the courses of the list, and the files that they include """
        includes = ConfigIncludes(self.tree, self.size, MAX_INCLUDES)
        files, errors = self.read_files(includes, { number: course
            for number, course in enumerate(courses) if is_include(course) })
        for number, course in enumerate(courses):
            place = str(course['include'])[:MAX_SHOWN_LENGTH] if is_include(course) \
                else str(number + 1)
            entry = CourseEntry(place, files.get(number, {}) if is_include(course) else course)
            if number in errors:
                entry.errors.append(include_error_text(errors[number]))
            elif not isinstance(entry.data, dict):
                entry.data = {}
                entry.errors.append(gettext('it is not an object'))
            self.courses.append(entry)
        maps, errors = self.read_files(includes, { number: entry.data['concept_map']
            for number, entry in enumerate(self.courses)
            if is_include(entry.data.get('concept_map')) })
        for number, concept_map in maps.items():
            self.courses[number].data['concept_map'] = concept_map
        for number, error in errors.items():
            entry = self.courses[number]
            path = str(entry.data.pop('concept_map')['include'])[:MAX_SHOWN_LENGTH]
            entry.errors.append(f'{path}: {include_error_text(error)}')
        for entry in self.courses:
            if not is_text(entry.data):
                entry.data = {}
                entry.errors.append(gettext('it has characters that are not valid'))
        known = { *PLAN_FIELDS, *OUTLINE_FIELDS, *NOTE_FIELDS }
        for entry in self.courses:
            entry.errors += [gettext('the field %(field)s is unknown',
                field=field[:MAX_SHOWN_LENGTH]) for field in entry.data if field not in known]

    def read_files(self, includes: ConfigIncludes, entries: dict) -> tuple:
        """ Return the objects of the files of the includes, {key: object}, and the codes of the
        errors of the ones that cannot be used, {key: code} """
        errors = {}
        if self.tree is None:
            return {}, dict.fromkeys(entries, NO_REPO)
        return includes.read(entries, errors), errors

def is_text(value) -> bool:
    """ Return whether UTF-8 carries all the texts of the value: an escape of JSON or YAML may be
    half of a character (a lone surrogate), which no page can show """
    return vyg.utf8_size(json.dumps(value, ensure_ascii=False)) is not None

def include_error_text(code: str) -> str:
    """ Return why a file could not be included, by the code of its error """
    if code == NO_REPO:
        return gettext('a file that you send cannot include others: load it from a repository, or'
            ' write its courses in it')
    if code == 'too_many_includes':
        return gettext('the file includes up to %(count)d files', count=MAX_INCLUDES)
    if code == 'not_object':
        return gettext('it is not an object')
    return str(INCLUDE_TEXTS[code])

def config_error_text(error: ConfigError) -> str:
    """ Return why the file cannot be read """
    if error.code == 'too_big':
        return gettext('The file %(file)s has more than 1 MiB.', file=error.params['file'])
    if error.code == 'not_object':
        return gettext('The file is not a curriculum, an object with plan, locales, and courses.')
    return gettext('The file is not valid YAML nor JSON: %(error)s',
        error=' '.join(error.params['error'].split()))
