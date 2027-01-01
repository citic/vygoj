""" The load of a curriculum file in a study plan (outlines/curriculum_load.py), for who manages the
degrees of its unit: the page of the unit sends the file, or chooses one of the repos of the user,
the user sees what it changes, or its errors, and confirms it. Nothing is stored before. Updating
the repo never changes the plan """
import dataclasses

import flask
from flask_babel import gettext, ngettext

from config_file import CURRICULUM_FILES, MAX_SIZE, find
from db import db
from degrees.degree import StudyPlan
from outlines.curriculum_file import CurriculumError, CurriculumFile
from outlines.map_change import refresh_plan
from outlines.curriculum_load import CurriculumLoad
from outlines.plans_file import PlanEntry, PlansFile
from repos.git_repo import COMMIT_PATTERN, GitError
from repos.git_tree import GitTree
from repos.professor_repo import ProfessorRepo
from table_file import is_confirmed, read_table_file
from units.unit_access import UnitAccess
from units.unit_change import find_allowed, find_for_change
from units.unit_controller import UnitController
from users import has_role

# Most bytes of the fields of the form that loads a curriculum, instead of the 500 kB of Flask
# (MAX_FORM_MEMORY_SIZE), only in its route (set_form_size() of main.py): the confirmation sends the
# text of the file again in a field, where browsers write each new line with two characters
MAX_LOAD_FORM_SIZE = 2 * MAX_SIZE

@dataclasses.dataclass
class CurriculumSource:
    """ Where the file of a request comes from """
    curriculum: CurriculumFile
    # The fields that the confirmation sends again, {name: value}, so it loads the same file
    fields: dict
    # What the activity log keeps
    event: dict
    # The plan in the list of the repo, or None for a file that the user sent
    listed: PlanEntry | None = None

    @staticmethod
    def sent(plan_code: str) -> 'CurriculumSource':
        """ Return the curriculum of the plan of the code in the repo that the form chose, in the
        commit that the user reviewed or else the last one, or the file that the form sent. Raise
        CurriculumError if there is none """
        if 'repo_id' in flask.request.form:
            return CurriculumSource.of_repo(flask.request.form.get('repo_id', type=int), plan_code)
        try:
            text = CurriculumSource.sent_text()
        except ValueError as error:
            raise CurriculumError(gettext('The file must be a YAML or JSON file in UTF-8 of up to'
                ' 1 MiB. A longer curriculum may be in several files.')) from error
        return CurriculumSource(CurriculumFile.of_text(text), { 'text': text },
            { 'source': 'file' })

    @staticmethod
    def sent_text() -> str:
        """ Return the text of the file that the form sent, or the one that the confirmation sent
        again. Raise ValueError if it is not a text of up to MAX_SIZE bytes, the limit of the files
        of the repos """
        if not is_confirmed():
            return read_table_file(flask.request.files.get('curriculum'), max_size=MAX_SIZE)
        # The new lines that the browser wrote with two characters do not count twice
        text = flask.request.form.get('text', '').replace('\r\n', '\n')
        if len(text.encode()) > MAX_SIZE:
            raise ValueError('too large')
        return text

    @staticmethod
    def of_repo(repo_id: int | None, plan_code: str) -> 'CurriculumSource':
        """ Return the curriculum of the plan of the code in the repo of the logged user with the
        given id """
        repo = ProfessorRepo.find(flask.session['user']['email'], repo_id)
        if repo is None:
            raise CurriculumError(gettext('You do not have this repository anymore.'))
        clone, commit = repo.clone(), flask.request.form.get('commit', '')
        try:
            if not COMMIT_PATTERN.fullmatch(commit):
                commit = clone.head()
            plans = PlansFile.of_tree(GitTree(clone.path, commit))
            listed = plans.find_plan(plan_code)
            curriculum = plans.read_curriculum(listed)
        except GitError as error:
            raise CurriculumError(gettext('The repository %(repo)s cannot be read. Update it in'
                ' your repositories, and try again.', repo=repo.folder)) from error
        return CurriculumSource(curriculum, { 'repo_id': repo.id, 'commit': commit },
            { 'source': 'repo', 'repo_id': repo.id, 'commit': commit }, listed)

class CurriculumLoadController:
    """ Loads the curriculum of a study plan """

    @staticmethod
    def load(plan_id: int):
        """ Show what the file of the form changes in the plan of the given id, or store it if the
        user confirmed it (confirm=1) """
        plan = find_allowed(StudyPlan, plan_id, UnitAccess())
        page_url = flask.url_for('get_unit', unit_id=plan.unit.id, plan=plan.id,
            _anchor='curriculum')
        plan_code = plan.code
        # Forget the units and the plan, which may change before they are locked
        db.session.rollback()
        try:
            # A large file takes seconds to parse, so it is read before the lock, which the changes
            # of other users wait for, and only for who may change the plan
            source = CurriculumSource.sent(plan_code)
            plan, access = find_for_change(StudyPlan, plan_id)
            load = CurriculumLoad(plan, access, source.curriculum)
            # The plan may have changed since the page showed the changes
            if not is_confirmed() or load.errors:
                return CurriculumLoadController.render(load, source, page_url)
            load.store(source.event)
            refresh_plan(plan)
        except CurriculumError as error:
            flask.flash(str(error), 'error')
            return flask.redirect(page_url)
        outlines = sum(row.stores_outline for row in load.rows)
        flask.flash(gettext('The curriculum was loaded.') + (' ' + ngettext('%(num)d outline is'
            ' ready to be published.', '%(num)d outlines are ready to be published.', outlines)
            if outlines else ''), 'success')
        return flask.redirect(page_url)

    @staticmethod
    def render(load: CurriculumLoad, source: CurriculumSource, page_url: str):
        """ Show what the file changes and the button that loads it, or its errors """
        plan = load.plan
        return flask.render_template('curriculum_load.html', it={
            'title': gettext('Load the curriculum of plan %(plan)s of %(degree)s', plan=plan.code,
                degree=plan.degree.full_name()),
            'user': flask.session.get('user'),
            'plan': plan,
            'load': load,
            'differences': source.listed.differences(plan) if source.listed else [],
            'fields': source.fields,
            'breadcrumbs': UnitController.unit_links(plan.unit, page_url),
            'back_url': page_url,
        })

def curriculum_repos() -> list:
    """ Return the repos of the logged user whose last commit has a list of study plans, which
    the form of the page of the unit offers """
    if not has_role('professor'):
        return []
    found = []
    for repo in ProfessorRepo.of_user(flask.session['user']['email']):
        clone = repo.clone()
        try:
            if clone.is_clone() and find(GitTree(clone.path, clone.head()), '', CURRICULUM_FILES):
                found.append(repo)
        except GitError:
            # A clone that git cannot read has no curriculum. Its page tells it
            continue
    return found
