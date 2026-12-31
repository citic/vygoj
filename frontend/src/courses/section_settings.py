""" The changes of the settings of a section (courses/section_form.py), which are the ones of every
section of its team when somebody coordinates its course (courses/section_team.py): what they
change for the students, which the professor confirms first, and their storage, in all the sections
or in none. See "Settings of a team" in design/readme.adoc """
import datetime
import typing

import flask
from flask_babel import gettext, ngettext
from sqlalchemy.exc import IntegrityError

import vyg
from activity_log import log_event
from content.material_warnings import warning_text
from courses.course_controller import CourseController, empty_course
from courses.course_grade import store_grades
from courses.course_section import CourseSection, section_code, section_numbers
from courses.period_changes import PERIOD_FIELDS, PeriodChanges, period_changes
from courses.repo_course import RepoCourse
from courses.section_assistant import SectionAssistant
from courses.section_form import SectionForm
from courses.section_repository import (RepoChanges, prepare_version, release_version,
    repo_changes, repo_error, show_repo, tell_drafts)
from courses.section_team import OWN_PERIOD_FIELDS, SHARED_FIELDS, SectionTeam
from db import db

# Headers of the pages with the password of a section: the browser does not keep them in its disk
NO_STORE = { 'Cache-Control': 'no-store' }

class SectionEffects(typing.NamedTuple):
    """ What a change of the settings does to the students of some sections, the same to all """
    sections: list
    # The dates of the contents that change, or None
    dates: PeriodChanges | None
    # What another repo does not have, or None
    repo: RepoChanges | None

class SectionState(typing.NamedTuple):
    """ What a section had before a change, for the activity log """
    values: dict
    password: str | None
    configured: bool
    course: RepoCourse | None
    commit: str | None

    @staticmethod
    def of(section: CourseSection) -> 'SectionState':
        """ Return what the section has now """
        return SectionState(section.values(), section.password, section.configured,
            section.course, section.commit)

    def changes(self, section: CourseSection) -> dict:
        """ Return what changed in the section since then, for the activity log, as
        {field: [old, new]} """
        changes = edit_changes(self.values, self.password, section)
        if self.configured != section.configured:
            changes['configured'] = [self.configured, section.configured]
        if self.course != section.course:
            changes['repo'] = [repo and repo.repo_path() for repo in (self.course, section.course)]
        if self.commit != section.commit:
            changes['commit'] = [self.commit, section.commit]
        return changes

class SettingsChange:
    """ What a valid form changes in its section, and in the other ones of its team """

    def __init__(self, form: SectionForm):
        self.form, self.team, self.section = form, form.team, form.team.section
        self.course = form.course_id.data and db.session.get(RepoCourse, form.course_id.data)
        # The version of the repo that the other sections take: the one of this section, unless it
        # changes its repo too, to its last pull
        self.keeps_repo = self.course == self.section.course
        self.commit = self.section.commit if self.keeps_repo else self.course and self.course.commit
        # The sections that get another repo, and the ones that get the period of the form
        self.moved = self.team.to_move(self.course)
        shares_period = form.share_period is not None and form.share_period.data
        self.in_period = [self.section, *(self.team.in_same_period() if shares_period else ())]

    def check(self) -> bool:
        """ Return whether the sections may show the repo of the form, or add the error to it """
        error = repo_error(self.moved, self.course)
        if error:
            self.form.course_id.errors = [*self.form.course_id.errors, error]
        return error is None

    def new_version(self, section: CourseSection) -> vyg.Course | None:
        """ Return the course that a section that gets another repo would show, or None if it cannot
        be loaded """
        if self.course is None:
            return empty_course(section)
        return CourseController.load_course(self.course, self.section if self.keeps_repo else None)

    def new_period(self, section: CourseSection) -> dict:
        """ Return the values of the section that change the dates of its contents
        (PERIOD_FIELDS), after the change """
        if section == self.section:
            return { name: getattr(self.form, name).data for name in PERIOD_FIELDS }
        return { name: getattr(self.form, name).data if name in OWN_PERIOD_FIELDS
            and section in self.in_period else getattr(section, name) for name in PERIOD_FIELDS }

    def effects(self) -> list:
        """ Return what the change does to the students of the sections, which are not changed, as
        SectionEffects, only the ones that the professor confirms """
        effects, now = [], datetime.datetime.now(datetime.timezone.utc)
        for section in self.team.sections:
            is_moved = section in self.moved
            version = self.new_version(section) if is_moved else None
            effects.append((section, (period_changes(section, self.new_period(section), now,
                is_moved, version), repo_changes(section, version) if is_moved else None)))
        return [SectionEffects(sections, *values) for sections, values in join_equal(effects)
            if values != (None, None)]

    def title(self) -> str:
        """ Return the title of the page that confirms the change """
        section = self.section
        if len(self.team.shown_sections) > 1:
            return gettext('Repository of %(name)s', name=section.course_name) if self.moved \
                else gettext('Dates of %(name)s', name=section.course_name)
        number = section.padded_number()
        return gettext('Repository of section %(number)s', number=number) if self.moved \
            else gettext('Dates of section %(number)s', number=number)

    def store(self) -> bool:
        """ Store the change in all the sections, log what changed in each one, and tell the
        professor. Return False, with the error, if it could not be stored in some of them """
        form, section, sections = self.form, self.section, self.team.sections
        states = { other.id: SectionState.of(other) for other in sections }
        if self.moved and self.course is not None \
                and not prepare_version(self.course, self.commit):
            return False
        for other in self.moved:
            show_repo(other, self.course, self.commit)
        form.store_in(section, form.number.numbers()[0])
        for other in sections:
            copy_fields(section, other, SHARED_FIELDS)
        for other in self.in_period:
            copy_fields(section, other, OWN_PERIOD_FIELDS)
            other.configured = True
        if not save_sections(form):
            return False
        for other in sections:
            SectionAssistant.refresh(other)
        db.session.commit()
        for other in sections:
            # Another repo has other exercises and concepts, and the grades keep the institution
            if (other in self.moved or other.institution_id
                    != states[other.id].values['institution_id']):
                store_grades(other.id)
        for repo_course, commit in { (states[other.id].course, states[other.id].commit)
                for other in self.moved }:
            release_version(repo_course, commit)
        for other in sections:
            log_changes(other, states[other.id].changes(other), self.team)
        self.tell()
        return True

    def tell(self):
        """ Tell the professor that the settings were saved, and in which sections """
        shown = self.team.shown_sections
        flask.flash(ngettext('Section %(numbers)s of %(name)s saved.',
            'Sections %(numbers)s of %(name)s saved.', len(shown),
            numbers=section_numbers(shown) if len(shown) > 1 else self.section.padded_number(),
            name=self.section.course_name), 'success')
        if self.moved and self.course is not None:
            tell_drafts(self.course)

def join_equal(pairs: list) -> list:
    """ Return the pairs of a section and a value as pairs of the sections with an equal value, and
    that value, in their order. The values are not hashable """
    groups = []
    for section, value in pairs:
        group = next((sections for sections, other in groups if other == value), None)
        if group is None:
            groups.append(([section], value))
        else:
            group.append(section)
    return groups

def copy_fields(source: CourseSection, section: CourseSection, names: tuple):
    """ Copy the fields of the given names of a section to another one, or to itself """
    for name in names:
        setattr(section, name, getattr(source, name))

def edit_changes(old_values: dict, old_password: str | None, section: CourseSection) -> dict:
    """ Return what a change did in the section, stored already, from its old values
    (CourseSection.values()) and password, for the activity log, as {field: [old, new]}. The
    password tells only whether it had one and has one, also when another one replaced it """
    new_values = section.values()
    changes = { name: [old, new_values[name]]
        for name, old in old_values.items() if old != new_values[name] }
    if section.password != old_password:
        changes['password'] = [old_values['password'], new_values['password']]
    return changes

def log_changes(section: CourseSection, changes: dict, team: SectionTeam):
    """ Log what changed in the section, if anything, with the code of the team whose coordinator
    changed all its sections, if any """
    if changes:
        log_event('section_edit', { 'section_id': section.id, 'changes': changes,
            **team.log_values() }, course=section.course_name,
            section_code=section_code(section))

def store_password(form: SectionForm):
    """ Store the password of the valid form of a professor who only sees the other settings of the
    section, log whether it changed, and tell it """
    section = form.team.section
    state = SectionState.of(section)
    section.password = form.password.data or None
    db.session.commit()
    log_changes(section, state.changes(section), form.team)
    flask.flash(gettext('The enrollment password of section %(number)s of %(name)s was saved.',
        number=section.padded_number(), name=section.course_name), 'success')

def save_settings(form: SectionForm):
    """ Store the valid form of a section, confirmed first (confirm=1) if its students lose
    something, and return the answer: the page that asks it, or the home page. Return None if the
    form has errors, which it tells. Who only sees the settings changes the password, if the section
    may have one """
    if form.read_only:
        if form.password is not None:
            store_password(form)
        return flask.redirect(home_url(form.team))
    change = SettingsChange(form)
    if not change.check():
        return None
    if (flask.request.form.get('confirm') != '1'
            and (page := confirm_settings(change)) is not None):
        return page
    return flask.redirect(home_url(form.team)) if change.store() else None

def confirm_settings(change: SettingsChange):
    """ Return the page that asks the professor to confirm the form of a section, with the dates of
    the contents that it changes for the students of each section, and what they lose with another
    repo, or None if there is nothing to confirm. It has the form in hidden fields, also the
    password of the section, so the browser does not store the page """
    effects = change.effects()
    if not effects:
        return None
    section, has_team = change.section, len(change.team.shown_sections) > 1
    return flask.render_template('section_dates.html', it={
        'title': change.title(),
        'user': flask.session.get('user'),
        'section': section,
        'fields': change.form.sent_values(),
        # What changes in each group of sections, with their numbers if the team has several ones
        'effects': [{
            'numbers': section_numbers(effect.sections) if has_team else '',
            'count': len(effect.sections),
            'changes': effect.dates,
            'has_repo': effect.sections[0].course is not None,
            'lost': effect.repo.lost if effect.repo else [],
            'pages': page_warnings(effect.repo.pages if effect.repo else []),
        } for effect in effects],
        'breadcrumbs': [
            { 'href': home_url(change.team), 'text': section.course_name },
            { 'href': flask.url_for('get_section', section_id=section.id),
                'text': section_code(section) }],
    }), 200, NO_STORE

def home_url(team: SectionTeam) -> str:
    """ Return the list of the home page that has the section of the team: the ones that the logged
    user coordinates, or else the ones that they teach """
    return flask.url_for('get_index',
        _anchor='coordinated_courses' if team.coordinates else 'taught_courses')

def page_warnings(changes: list | None) -> list | None:
    """ Return the changes of the pages that the students answered (section_changes()) with their
    texts, [(page, [text])] """
    return None if changes is None else [(page, [warning_text(code, params)
        for code, params in page_changes]) for page, page_changes in changes]

def save_sections(form: SectionForm, new_sections: list = ()) -> bool:
    """ Store the new sections, or the changes of a section, all or none. Return False, with
    the error in the form, if the course has another section with the same code: the same
    year, term, campus code, and number (e.g. a professor saved it meanwhile), or if somebody
    deleted its institution or a unit of it meanwhile """
    db.session.add_all(new_sections)
    try:
        db.session.commit()
        return True
    except IntegrityError as error:
        db.session.rollback()
        constraint = error.orig.diag.constraint_name
        if constraint == 'course_sections_institution_id_fkey':
            form.institution_id.errors.append(gettext('This institution was deleted. Choose'
                ' another one.'))
            return False
        if constraint == 'section_units_unit_id_fkey':
            form.unit_ids.errors.append(gettext('An academic unit was deleted. Choose the'
                ' units again.'))
            return False
        form.number.errors.append(gettext(
            'The course has another section with this number in the same year, term, and'
            ' campus code, maybe of another professor.'))
        return False
