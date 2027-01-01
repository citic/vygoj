""" The update of a section to the last version of its course, the last pull of the repo that it
shows, and, when somebody coordinates the course, of all the sections of its team that show that
repo (courses/section_team.py), which the professor confirms first if it changes something for
their students. See "Sections" and "Settings of a team" in design/readme.adoc """
import datetime

import flask
from flask_babel import gettext, ngettext

from activity_log import log_event
from courses.course_controller import CourseController
from courses.course_grade import store_grades
from courses.course_section import CourseSection, section_code, section_numbers
from courses.material_dates import CourseDates, date_changes
from courses.section_assistant import SectionAssistant
from courses.section_repository import prepare_version, release_version, tell_drafts
from courses.section_settings import home_url, join_equal, page_warnings
from courses.section_team import SectionTeam
from db import db
from pages.page_changes import section_changes

class SectionUpdateController:
    """ Updates the sections to the last pull of their repo """

    @staticmethod
    def update(section_id: int):
        """ Make the section, and the ones of its team with the same repo, show the last version of
        their course, the commit of the last pull of its repo, and release their old commits if no
        other section shows them. If the changes of the pages would affect the answers that their
        students gave to their questions, the dates of their contents change, or they cannot be
        compared, the professor confirms it first (confirm=1 in the form). The page of the section
        sends return_to=section, so the professor goes back to it, and the home page sends
        nothing """
        team = SectionTeam.find(section_id, to_change=True)
        section, repo_course = team.section, team.section.course
        if not team.may_configure:
            flask.abort(403)
        # A section without a repo has no button to update it
        if repo_course is None:
            flask.abort(404)
        # Only this value is read, never a URL of the request, which would be an open redirect
        back_url = (flask.url_for('get_section', section_id=section.id)
            if flask.request.form.get('return_to') == 'section' else home_url(team))
        old = [other for other in team.sections if other.course == repo_course
            and other.commit != repo_course.commit]
        if repo_course.hidden:
            flask.flash(gettext('The repository of %(name)s does not have the course anymore.',
                name=repo_course.name), 'error')
        elif not old:
            flask.flash(gettext('Section %(number)s of %(name)s already shows the last version.',
                number=section.padded_number(), name=repo_course.name), 'info')
        elif (flask.request.form.get('confirm') != '1'
                and (effects := update_effects(old))):
            return confirm_update(team, effects, back_url)
        elif prepare_version(repo_course, repo_course.commit):
            show_last_version(old, team)
            shown = [other for other in old if other.is_shown()] or [section]
            flask.flash(ngettext('Section %(numbers)s of %(name)s updated.',
                'Sections %(numbers)s of %(name)s updated.', len(shown),
                numbers=section_numbers(shown), name=repo_course.name), 'success')
            tell_drafts(repo_course)
        return flask.redirect(back_url)

def show_last_version(sections: list, team: SectionTeam):
    """ Make the sections, which show the same repo, show its last pull, all or none, release their
    old commits, and log each one """
    repo_course = team.section.course
    old_commits = { section.id: section.commit for section in sections }
    for section in sections:
        section.commit = repo_course.commit
        SectionAssistant.refresh(section)
    db.session.commit()
    for section in sections:
        store_grades(section.id)
    for commit in set(old_commits.values()):
        release_version(repo_course, commit)
    team_data = { 'team_code': team.team.code() } if team.coordinates else {}
    for section in sections:
        log_event('section_update', { 'section_id': section.id,
            'commit': [old_commits[section.id], section.commit], **team_data },
            course=section.course_name, section_code=section_code(section))

def update_changes(section: CourseSection, now: datetime.datetime) -> tuple:
    """ Return the changes of the last version of the course of the section that its professor
    confirms before the update: the ones of the pages that its students answered
    (section_changes()), and the ones of the dates of its contents (date_changes()) at the moment
    now, each of them None if the versions cannot be compared """
    old_course = CourseController.section_course(section)
    new_course = CourseController.load_course(section.course, shown_in=section)
    dates = (date_changes(CourseDates(old_course, section, now),
        CourseDates(new_course, section, now)) if old_course and new_course else None)
    return section_changes(section, new_course), dates

def update_effects(sections: list) -> list:
    """ Return the changes that the professor confirms before the update of the sections, as
    [(sections, update_changes())], the sections with the same ones together. The dates tell how
    long is left, so all of them are at the same moment """
    now = datetime.datetime.now(datetime.timezone.utc)
    effects = join_equal([(section, update_changes(section, now)) for section in sections])
    return [(group, changes) for group, changes in effects if changes != ([], [])]

def confirm_update(team: SectionTeam, effects: list, back_url: str):
    """ Ask the professor to confirm the update, with the changes of the pages of each group of
    sections that would affect the answers of their students, and the ones of the dates of their
    contents (update_effects()). The form of the confirmation, and its Cancel, go back where the
    update came from """
    has_team = len(team.shown_sections) > 1
    return flask.render_template('section_update.html', it={
        'title': gettext('Update the sections of %(name)s', name=team.section.course_name)
            if has_team else gettext('Update section %(number)s',
                number=team.section.padded_number()),
        'user': flask.session.get('user'),
        'section': team.section,
        'effects': [{
            'numbers': section_numbers(sections) if has_team else '',
            'count': len(sections),
            'changes': page_warnings(changes),
            'dates': dates,
        } for sections, (changes, dates) in effects],
        'return_to': 'section' if flask.request.form.get('return_to') == 'section' else None,
        'back_url': back_url,
    })
