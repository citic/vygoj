""" The load of a curriculum file in a study plan (outlines/curriculum_load.py), for who manages the
degrees of its unit: the page of the unit sends the file, or chooses one of the repos of the user,
the user sees what it changes, or its errors, and confirms it. Nothing is stored before. Updating
the repo never changes the plan """
import dataclasses

import flask
from flask_babel import gettext, ngettext

from config_file import CURRICULUM_FILES, find
from degrees.degree import StudyPlan
from outlines.curriculum_file import CurriculumError, CurriculumFile
from outlines.map_change import refresh_plan
from outlines.curriculum_load import CurriculumLoad
from repos.git_repo import COMMIT_PATTERN, GitError
from repos.git_tree import GitTree
from repos.professor_repo import ProfessorRepo
from table_file import MAX_REVIEWED_SIZE, is_confirmed, read_table_file
from units.unit_change import find_for_change
from units.unit_controller import UnitController
from users import has_role

@dataclasses.dataclass
class CurriculumSource:
    """ Where the file of a request comes from """
    curriculum: CurriculumFile
    # The fields that the confirmation sends again, {name: value}, so it loads the same file
    fields: dict
    # What the activity log keeps
    event: dict

    @staticmethod
    def sent() -> 'CurriculumSource':
        """ Return the file of the repo that the form chose, in the commit that the user reviewed or
        else the last one, or the file that it sent. Raise CurriculumError if there is none """
        if 'repo_id' in flask.request.form:
            return CurriculumSource.of_repo(flask.request.form.get('repo_id', type=int))
        if is_confirmed():
            text = flask.request.form.get('text', '')
        else:
            try:
                text = read_table_file(flask.request.files.get('curriculum'),
                    max_size=MAX_REVIEWED_SIZE)
            except ValueError as error:
                raise CurriculumError(gettext('The file must be a YAML or JSON file in UTF-8 of up'
                    ' to %(size)d kB. A longer curriculum may be in several files, or in a'
                    ' repository.', size=MAX_REVIEWED_SIZE // 1000)) from error
        return CurriculumSource(CurriculumFile.of_text(text), { 'text': text },
            { 'source': 'file' })

    @staticmethod
    def of_repo(repo_id: int | None) -> 'CurriculumSource':
        """ Return the file of the repo of the logged user with the given id """
        repo = ProfessorRepo.find(flask.session['user']['email'], repo_id)
        if repo is None:
            raise CurriculumError(gettext('You do not have this repository anymore.'))
        clone, commit = repo.clone(), flask.request.form.get('commit', '')
        try:
            if not COMMIT_PATTERN.fullmatch(commit):
                commit = clone.head()
            curriculum = CurriculumFile.of_tree(GitTree(clone.path, commit))
        except GitError as error:
            raise CurriculumError(gettext('The repository %(repo)s cannot be read. Update it in'
                ' your repositories, and try again.', repo=repo.folder)) from error
        return CurriculumSource(curriculum, { 'repo_id': repo.id, 'commit': commit },
            { 'source': 'repo', 'repo_id': repo.id, 'commit': commit })

class CurriculumLoadController:
    """ Loads the curriculum of a study plan """

    @staticmethod
    def load(plan_id: int):
        """ Show what the file of the form changes in the plan of the given id, or store it if the
        user confirmed it (confirm=1) """
        plan, access = find_for_change(StudyPlan, plan_id)
        page_url = flask.url_for('get_unit', unit_id=plan.unit.id, plan=plan.id,
            _anchor='curriculum')
        try:
            source = CurriculumSource.sent()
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
            'fields': source.fields,
            'breadcrumbs': UnitController.unit_links(plan.unit, page_url),
            'back_url': page_url,
        })

def curriculum_repos() -> list:
    """ Return the repos of the logged user whose last commit has the file of a curriculum, which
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
