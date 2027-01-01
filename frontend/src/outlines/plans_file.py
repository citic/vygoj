""" The list of the study plans of an academic unit, the file curriculum.yaml or curriculum.json
(CURRICULUM_FILES) in the root of a repo of who manages the unit, e.g. in YAML:

    plans:                        # by the date when they start
      - code: "420705"
        title: Bachillerato en Computación con varios énfasis
        start_year: 2017          # without it, the plan is in preparation
        start_term: I
        curriculum: {include: 420705/plan.yaml}

The curriculum of a plan is an object with its courses (outlines/curriculum_file.py), or the include
of its file. Each load is of a plan, so it reads only the files of that one. The title and the start
are never loaded, since another start may put another plan in force: who manages the unit sees the
ones that are not as in VygOJ, and changes them in the form of the plan.

The file is untrusted, as every configuration file (config_file.py), and what is not valid is an
error for the user, as in the curriculum of a plan. See "Load of a curriculum" in
design/readme.adoc """
import dataclasses

from flask_babel import gettext

from config_file import CURRICULUM_FILES, ConfigError, ConfigFile
from config_includes import ConfigIncludes, is_include
from courses.course_section import TERMS
from degrees.degree import (MAX_CODE_LENGTH, MAX_PLANS, MAX_START_YEAR, MAX_TITLE_LENGTH,
    MIN_START_YEAR, StudyPlan, start_name)
from outlines.curriculum_file import (MAX_INCLUDES, NOTE_FIELDS, CurriculumError, CurriculumFile,
    config_error_text, include_error_text, is_text, read_plan_code, shown)
from repos.git_tree import GitTree

# Fields of a plan of the list, besides the ones for the authors, which the judge ignores
ENTRY_FIELDS = ('code', 'title', 'start_year', 'start_term', 'curriculum')

@dataclasses.dataclass
class PlanEntry:
    """ A study plan of the list """
    code: str
    # Its title, or None if the file does not tell it
    title: str | None
    # Year and term when it starts, or None and empty while it is in preparation
    start_year: int | None
    start_term: str
    # The object with its courses, or the include of its file
    curriculum: dict

    @staticmethod
    def read(data, number: int) -> 'PlanEntry':
        """ Return the plan of the object, the one of the given number in the list, from 1. Raise
        CurriculumError if it is not valid """
        if not isinstance(data, dict):
            raise entry_error(number, gettext('it is not an object'))
        code = read_plan_code(data.get('code'))
        if not code:
            raise entry_error(number, gettext('it has no code'))
        if len(code) > MAX_CODE_LENGTH:
            raise entry_error(number, gettext('the field %(field)s is not valid', field='code'))
        if unknown := [field for field in data if field not in ENTRY_FIELDS + NOTE_FIELDS]:
            raise entry_error(code, gettext('the field %(field)s is unknown',
                field=shown(unknown[0])))
        if 'curriculum' not in data:
            raise entry_error(code, gettext('it has no curriculum, e.g. curriculum: {include:'
                ' plan.yaml}'))
        for field, is_valid in ENTRY_CHECKS.items():
            if field in data and not is_valid(data[field]):
                raise entry_error(code, gettext('the field %(field)s is not valid', field=field))
        if 'start_term' in data and 'start_year' not in data:
            raise entry_error(code, gettext('it has the term when it starts, but not the year'))
        return PlanEntry(code, data.get('title'), data.get('start_year'),
            data.get('start_term', ''), data['curriculum'])

    def differences(self, plan: StudyPlan) -> list:
        """ Return the warnings about the data of the plan that are not the ones of the file, which
        the load does not change """
        texts = []
        if self.title is not None and self.title.split() != plan.title.split():
            texts.append(gettext('The title of the plan is “%(title)s” in the repository, but'
                ' “%(current)s” in VygOJ.', title=self.title, current=plan.title or '—'))
        start, current = start_name(self.start_year, self.start_term), plan.start_name()
        if start != current:
            in_preparation = gettext('In preparation')
            texts.append(gettext('The start of the plan is “%(start)s” in the repository, but'
                ' “%(current)s” in VygOJ.', start=start or in_preparation,
                current=current or in_preparation))
        return texts

# Whether the value of each field is valid, but for the code
ENTRY_CHECKS = {
    'title': lambda value: isinstance(value, str) and len(value) <= MAX_TITLE_LENGTH
        and is_text(value),
    'start_year': lambda value: isinstance(value, int) and not isinstance(value, bool)
        and MIN_START_YEAR <= value <= MAX_START_YEAR,
    'start_term': lambda value: isinstance(value, str) and value in TERMS,
    'curriculum': lambda value: isinstance(value, dict),
}

class PlansFile(ConfigFile):
    """ The list of study plans of the root of a repo """
    FILENAMES = CURRICULUM_FILES

    def __init__(self, tree: GitTree):
        """ tree has the files of the commit of the repo """
        super().__init__(tree)
        # PlanEntry[]
        self.plans = []

    @staticmethod
    def of_tree(tree: GitTree) -> 'PlansFile':
        """ Return the file of the root of the commit of a repo. Raise CurriculumError if it has
        none, or it cannot be used """
        try:
            found = PlansFile(tree).load('')
        except ConfigError as error:
            raise CurriculumError(config_error_text(error)) from error
        if found is None:
            raise CurriculumError(gettext('The root of the repository has none of these files:'
                ' %(names)s.', names=', '.join(CURRICULUM_FILES)))
        return found

    def interpret(self, data: dict) -> 'PlansFile':
        """ Read the object of the file, and return the file. Raise CurriculumError if it is not a
        list of study plans """
        if unknown := [field for field in data if field not in ('plans', *NOTE_FIELDS)]:
            raise CurriculumError(gettext('The file %(file)s of the root of the repository has the'
                ' field %(field)s, but it only has plans, the list of the study plans.',
                file=self.filename, field=shown(unknown[0])))
        plans = data.get('plans')
        if not isinstance(plans, list) or not plans:
            raise CurriculumError(gettext('The file %(file)s of the root of the repository has no'
                ' plans, the list of the study plans.', file=self.filename))
        if len(plans) > MAX_PLANS:
            raise CurriculumError(gettext('The file %(file)s has more than %(count)d study plans.',
                file=self.filename, count=MAX_PLANS))
        codes = set()
        for number, plan in enumerate(plans, 1):
            entry = PlanEntry.read(plan, number)
            if entry.code.lower() in codes:
                raise entry_error(entry.code, gettext('it is twice in the list'))
            codes.add(entry.code.lower())
            self.plans.append(entry)
        return self

    def find_plan(self, code: str) -> PlanEntry:
        """ Return the plan of the code, without regard to case. Raise CurriculumError if the file
        does not have it """
        entry = next((entry for entry in self.plans if entry.code.lower() == code.lower()), None)
        if entry is None:
            raise CurriculumError(gettext('The repository does not have the plan %(plan)s, but'
                ' these ones: %(codes)s.', plan=code,
                codes=', '.join(entry.code for entry in self.plans)))
        return entry

    def read_curriculum(self, entry: PlanEntry) -> CurriculumFile:
        """ Return the curriculum of the plan, with the files that it includes, which have the
        limits of a single one together with this file. Raise CurriculumError if it cannot be
        used """
        includes = ConfigIncludes(self.tree, self.size, MAX_INCLUDES)
        if not is_include(entry.curriculum):
            return CurriculumFile(includes).read(entry.curriculum)
        path, errors = shown(entry.curriculum['include']), {}
        files = includes.read({ entry.code: entry.curriculum }, errors)
        if errors:
            raise CurriculumError(f'{path}: {include_error_text(errors[entry.code])}')
        try:
            return CurriculumFile(includes).read(files[entry.code])
        except CurriculumError as error:
            raise CurriculumError(f'{path}: {error}') from error

def entry_error(plan: str | int, error: str) -> CurriculumError:
    """ Return the error of a plan of the list, by its code, or its number if it has none """
    return CurriculumError(gettext('The plan %(plan)s of the list of study plans is not valid:'
        ' %(error)s.', plan=plan, error=error))
