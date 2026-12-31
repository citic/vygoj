""" Sections (groups) of courses: the form where a professor offers a prepared course in a new
section, the page of a section for its professor, with the progress of its students, its form, and
the form of its assessment scheme and of its nested schemes (courses/assessment_form.py), or of
another scheme with a name, which the section may use instead, and the enrollment of users in the
open sections (courses/course_section.py). Who coordinates the course of a section without teaching
it only sees its settings and its assessment, the ones of every section of its team
(courses/section_team.py, courses/scheme_owner.py), which the professors of the sections only read
then """

import flask
from flask_babel import gettext, ngettext
from sqlalchemy.exc import IntegrityError

from activity_log import log_event
from courses.course_section import (DURATION_WEEKS, MAX_YEAR, MAX_SECTIONS_PER_COURSE, MIN_YEAR,
    CourseSection, Enrollment, section_code, section_labels, section_numbers, taken_numbers)
from courses.assessment_form import (AssessmentForm, SchemeChoiceForm, SchemeFieldsets,
    assessment_form, choosable_roots, scheme_errors, tree_values)
from courses.assessment_scheme import MAX_NAME_LENGTH, AssessmentScheme
from courses.rubric import (Rubric, Scale, item_name_taken, remove_unused_items,
    sections_using_items)
from courses.rubric_form import rubric_key, scale_key
from courses.scheme_owner import SchemeOwner
from courses.scheme_tree import name_taken, remove_unused, section_label, sections_using
from courses.course_controller import CourseController
from courses.course_grade import store_grades
from courses.course_viewer import CourseViewer
from courses.repo_course import RepoCourse
from courses.section_assistant import SectionAssistant
from courses.section_average import section_average
from courses.section_calendar import form_calendar
from courses.section_form import SectionForm, padded_numbers
from courses.section_progress import section_progress
from courses.section_repository import first_weights, prepare_version, tell_drafts
from courses.section_roster import SectionRoster
from courses.section_settings import NO_STORE, save_sections, save_settings
from courses.section_team import SectionTeam
from courses.section_unit import MAX_SECTION_UNITS
from courses.signature_sheet import SignatureForm, least_count
from db import db
from students.admission import Admission
from users import MAX_PASSWORD_LENGTH, LoginAttempt, User, has_role

def taken_name_error(name: str, ref: str) -> str | None:
    """ Return the error of a name that another scheme, rubric, or scale has, by the kind of the
    given ref of the form of the schemes of a section (but the one of the ref), or None """
    rubric_id, scale_id = rubric_key(ref), scale_key(ref)
    if rubric_id is not None:
        if item_name_taken(Rubric, name, rubric_id if isinstance(rubric_id, int) else None):
            return gettext('Another rubric has this name.')
    elif scale_id is not None:
        if item_name_taken(Scale, name, scale_id if isinstance(scale_id, int) else None):
            return gettext('Another scale has this name.')
    elif name_taken(name, int(ref[1:]) if ref[:1] == 's' and ref[1:].isdigit() else None):
        return gettext('Another assessment scheme has this name.')
    return None

class SectionController:
    """ Routes of the sections: offer a course in a new section, show and edit a section and its
    assessment scheme, and enroll in it """

    @staticmethod
    def create(name: str):
        """ Show the form of a new section of the prepared course of the given name, and offer the
        course in that section, which shows the commit of the last pull of its repo, with an
        assessment scheme of its own, whose weights are the defaults for a course with concepts
        or without them (default_weights()) """
        repo_course = SectionController.own_course(name)
        form = SectionForm()
        # The course of the URL, and a section that no unit offers has no team
        del form.course_id
        del form.share_period
        if form.validate_on_submit():
            numbers = form.number.numbers()
            if CourseSection.count(repo_course.id) + len(numbers) > MAX_SECTIONS_PER_COURSE:
                flask.flash(gettext('The course %(name)s has too many sections.', name=name),
                    'error')
                return flask.redirect(flask.url_for('get_index'))
            sections, weights = [], first_weights(repo_course)
            for number in numbers:
                section = CourseSection(course=repo_course, commit=repo_course.commit,
                    assessment_scheme=AssessmentScheme(weights=weights))
                section.professor_ids = [User.logged_id()]
                form.store_in(section, number)
                sections.append(section)
            if (are_free(form, repo_course, sections[0], numbers)
                    and prepare_version(repo_course, repo_course.commit)
                    and save_sections(form, sections)):
                return finish_offer(repo_course, sections)
        return new_section_page(form, repo_course)

    @staticmethod
    def show(section_id: int):
        """ Show the page of a section of the logged professor, with the progress of its students
        and its forms, or only its forms for who coordinates its course without teaching it, and
        save the one of the settings (save_settings()), whose confirmation has a Cancel (cancel)
        that goes back to the form of the stored section. A scheme with a name in the URL
        (?scheme=<id>) shows in the Assessment tab, read only, which the section may use or copy
        instead of its own """
        # Its unit may be deleting it, or changing it in its offer
        team = SectionTeam.find(section_id, to_change=flask.request.method == 'POST')
        section = team.section
        if 'cancel' in flask.request.form:
            return flask.redirect(flask.url_for('get_section', section_id=section.id,
                _anchor='settings'))
        owner = SchemeOwner(team)
        shown = SectionController.shown_scheme(owner)
        if shown is not None and flask.request.method == 'GET':
            return SectionController.render(SectionForm.of_team(team, sent=False), section,
                assessment_form(owner, sent=False, shown=shown), tab='assessment')
        form = SectionForm.of_team(team)
        if form.validate_on_submit() and (answer := save_settings(form)) is not None:
            return answer
        return SectionController.render(form, section,
            tab='settings' if form.is_submitted() else None)

    @staticmethod
    def shown_scheme(owner: SchemeOwner) -> AssessmentScheme | None:
        """ Return the scheme with a name of the URL (?scheme=<id>) that the section, or its team,
        may use instead of its own, or None """
        scheme_id = flask.request.args.get('scheme', type=int)
        if scheme_id is None:
            return None
        return next((scheme for scheme in choosable_roots(owner) if scheme.id == scheme_id), None)

    @staticmethod
    def apply_assessment(section_id: int):
        """ Apply the form of the schemes of a section that the logged professor configures
        (AssessmentForm), to all the ones of its team or to none if they coordinate its course,
        delete the schemes without name that it left unused, log the tree of the scheme of each
        section before and after the change (assessment_apply), which backs the agreement of the
        students on it, tell which other sections the changes apply to, and go back to the
        Assessment tab of the page of the section, or show the form again with its errors """
        owner = SectionController.scheme_owner(section_id, to_change=True)
        form = assessment_form(owner)
        if form.validate_on_submit():
            before = section_trees(owner.sections)
            stored = [entry.stored for entry in (*form.entries, *form.rubric_items.rubrics,
                *form.rubric_items.scales) if entry.stored is not None]
            values = [item.values() for item in stored]
            if not SectionController.commit_schemes(owner, form.store()):
                form.form_errors.append(gettext('Another assessment scheme, rubric, or scale has'
                    ' one of these names. Change it and apply again.'))
            else:
                changed = [item for item, old in zip(stored, values) if item.values() != old]
                SectionController.applied(owner, before, changed)
                return flask.redirect(flask.url_for('get_section', section_id=owner.section.id,
                    _anchor='assessment'))
        return SectionController.render(SectionForm.of_team(owner.team, sent=False),
            owner.section, form, tab='assessment')

    @staticmethod
    def use_scheme(section_id: int):
        """ Make a section that the logged professor configures, or all the ones of its team, use
        another scheme with a name (SchemeChoiceForm), if it keeps the grades of their tasks
        (scheme_errors()), log it as an assessment_apply, and go back to the Assessment tab of its
        page, or show the scheme again with the errors """
        owner = SectionController.scheme_owner(section_id, to_change=True)
        form = SchemeChoiceForm()
        scheme = next((scheme for scheme in choosable_roots(owner)
            if scheme.id == form.scheme_id.data), None) if form.validate_on_submit() else None
        if scheme is None:
            flask.abort(400)
        before = section_trees(owner.sections)
        errors = scheme_errors(owner, scheme)
        if not errors and SectionController.commit_schemes(owner, scheme):
            SectionController.applied(owner, before, [])
            return flask.redirect(flask.url_for('get_section', section_id=section_id,
                _anchor='assessment'))
        db.session.rollback()
        for error in errors or [gettext('The scheme could not be applied. Try again.')]:
            flask.flash(error, 'error')
        return flask.redirect(flask.url_for('get_section', section_id=section_id,
            scheme=scheme.id, _anchor='assessment'))

    @staticmethod
    def scheme_owner(section_id: int, to_change: bool = False) -> SchemeOwner:
        """ Return the section of the given id, or its team, whose assessment the logged professor
        changes, or else stop the request with 404 if it does not exist, or 403. The other requests
        that change it, or that store grades of its students, wait until this one ends if it
        changes it (SectionTeam.find()) """
        team = SectionTeam.find(section_id, to_change)
        if not team.may_configure:
            flask.abort(403)
        return SchemeOwner(team)

    @staticmethod
    def commit_schemes(owner: SchemeOwner, scheme: AssessmentScheme) -> bool:
        """ Make the section, or all the ones of its team, use the scheme, delete the schemes,
        rubrics, and scales without name that the change left unused, and commit it. Return False,
        after a rollback, if another scheme, rubric, or scale took a name meanwhile """
        section_ids = [section.id for section in owner.sections]
        try:
            db.session.flush()
            owner.apply(scheme)
            db.session.flush()
            remove_unused(section_ids)
            remove_unused_items(section_ids)
            db.session.commit()
            return True
        except IntegrityError:
            db.session.rollback()
            return False

    @staticmethod
    def applied(owner: SchemeOwner, before: dict, changed: list) -> None:
        """ Log the tree of the scheme of each section before (section_trees()) and after a change,
        if it changed, store the grades of its students (courses/course_grade.py), and tell the
        professor that it was applied, also to the other sections that use the changed schemes,
        rubrics, or scales """
        after = section_trees(owner.sections)
        for section in owner.sections:
            if after[section.id] != before[section.id]:
                log_event('assessment_apply', { 'section_id': section.id,
                    'before': before[section.id], 'after': after[section.id],
                    **owner.team.log_values() }, course=section.course_name,
                    section_code=section_code(section))
        shown = owner.team.shown_sections if owner.team.coordinates else [owner.section]
        flask.flash(ngettext('Assessment of section %(numbers)s of %(name)s applied.',
            'Assessment of sections %(numbers)s of %(name)s applied.', len(shown),
            numbers=section_numbers(shown), name=owner.section.course_name), 'success')
        schemes = [item.id for item in changed if isinstance(item, AssessmentScheme)]
        rubrics = { item.id for item in changed if isinstance(item, Rubric) }
        scales = { item.id for item in changed if isinstance(item, Scale) }
        users = { other.id: other for other in (*sections_using(schemes),
            *sections_using_items(rubrics, scales)) } if changed else {}
        for section_id in sorted({ *users, *(section.id for section in owner.sections) }):
            store_grades(section_id)
        others = [section_label(other) for other in sorted(users.values(), key=lambda s: s.id)
            if other not in owner.sections]
        if others:
            flask.flash(gettext('The changes also apply to the sections that use the same'
                ' schemes, whose students must agree to them too: %(sections)s.',
                sections=', '.join(others)), 'warning')

    @staticmethod
    def check_scheme_name(section_id: int):
        """ Answer whether a name of a scheme, rubric, or scale (?name=...) is free for the form
        of the schemes of a section that the logged professor configures: no other scheme, rubric,
        or scale, by the kind of the given ref, has it, without regard to case, but the one of the
        ref (?ref=s<id>, r<id>, l<id>, or the ref of a new one), as JSON: {available, error} """
        SectionController.scheme_owner(section_id)
        name = flask.request.args.get('name', '', type=str).strip()
        ref = flask.request.args.get('ref', '', type=str)[:12]
        if len(name) > MAX_NAME_LENGTH:
            return { 'available': False, 'error': gettext('A name has at most %(max)d'
                ' characters.', max=MAX_NAME_LENGTH) }
        error = taken_name_error(name, ref) if name else None
        return { 'available': error is None, 'error': error or '' }

    @staticmethod
    def enroll(section_id: int):
        """ The logged user enrolls in an open section, if their study plans let them
        (Admission), with its password if it has one. Failed passwords are limited as logins
        (LoginAttempt), so they cannot be guessed """
        user_id = User.logged_id()
        if not user_id:
            flask.abort(401)
        section = CourseSection.find(section_id)
        if not section or not section.is_open():
            flask.abort(404)
        name = section.course_name
        password = flask.request.form.get('password', '')
        # Each section limits the attempts of each user, by their id, which is short
        key, address = f'section:{section.id}:{user_id}', flask.request.remote_addr
        overlap = Enrollment.find_overlap(section, user_id)
        obstacle = None if overlap else Admission(user_id).obstacle(section)
        enrolled = overlap is not None
        if overlap == section:
            flask.flash(gettext('You are enrolled in %(name)s already.', name=name), 'info')
        elif overlap:
            flask.flash(gettext('You are enrolled in section %(code)s of %(name)s, whose dates'
                ' overlap with the ones of section %(other)s.', code=section_code(overlap),
                name=name, other=section_code(section)), 'info')
        elif obstacle:
            log_event('course_enroll_failed', { 'section_id': section.id, 'obstacle': obstacle },
                course=name, section_code=section_code(section))
            flask.flash(Admission.explain(obstacle, section), 'error')
        elif not section.has_started():
            flask.flash(gettext('The enrollment in %(name)s opens on %(date)s.', name=name,
                date=section.start_date.isoformat()), 'info')
        elif LoginAttempt.is_blocked(key, address):
            log_event('course_enroll_failed', { 'section_id': section.id, 'blocked': True },
                course=name, section_code=section_code(section))
            flask.flash(gettext('Too many failed attempts. Try again later.'), 'error')
        elif len(password) > MAX_PASSWORD_LENGTH or not section.check_password(password):
            LoginAttempt.record_failure(key, address)
            log_event('course_enroll_failed', { 'section_id': section.id }, course=name,
                section_code=section_code(section))
            flask.flash(gettext('The enrollment password is not valid.'), 'error')
        elif Enrollment.add(section, user_id, self_enrolled=True):
            enrolled = True
            LoginAttempt.clear(key, address)
            log_event('course_enroll', { 'section_id': section.id }, course=name,
                section_code=section_code(section))
            flask.flash(gettext('You are enrolled in %(name)s, section %(number)s.', name=name,
                number=section.padded_number()), 'success')
        # The home page shows the list of the course: enrolled, or still available
        return flask.redirect(flask.url_for('get_index', _anchor=section.home_list(enrolled)))

    @staticmethod
    def own_course(name: str) -> RepoCourse:
        """ Return the prepared course of the given name of the logged professor: the one in the
        repo that the URL chooses (?repo=<id>), or else in the last repo of theirs that has it.
        Stop the request with 404 if it does not exist, or with 403 if it is in no repo of theirs
        """
        viewer = CourseViewer(name)
        if not viewer.courses:
            flask.abort(404)
        if not has_role('professor') or not viewer.owned:
            flask.abort(403)
        repo_id = flask.request.args.get('repo', type=int)
        prepared = [repo_course for repo_course in viewer.owned if not repo_course.hidden
            and repo_id in (None, repo_course.repo_id)]
        if not prepared:
            flask.abort(404)
        return prepared[0]

    @staticmethod
    def own_section(section_id: int) -> CourseSection:
        """ Return the section of the given id if the logged professor teaches it, whoever owns the
        repo of its course, or else stop the request with 404 if it does not exist, or 403 """
        section, user_id = CourseSection.find(section_id), User.logged_id()
        if not user_id or not section:
            flask.abort(404)
        if not has_role('professor') or not section.is_taught_by(user_id):
            flask.abort(403)
        return section

    @staticmethod
    def render(form: SectionForm, section: CourseSection, assessment: AssessmentForm = None,
            tab: str = None, roster: SectionRoster = None):
        """ Show the page of the section: the progress of its students in its exercises, in its
        concepts, and in its other tasks, the students themselves (Students, the given roster, or
        else a new one), the form of the section (Settings), and the form of its assessment schemes
        (Assessment, the given one, or else a new one), each one in a tab. The given tab (students,
        settings, or assessment) is selected after the professor sent its form, e.g. with errors.
        The form has the password of the section, whatever the tab, so the browser does not store
        the page. Who coordinates its course without teaching it gets only the last two ones
        (coordinator_page()) """
        name = section.course_name
        assessment = assessment or assessment_form(SchemeOwner(form.team), sent=False)
        if not form.team.teaches:
            return coordinator_page(form, assessment, tab)
        course = CourseController.section_course(section)
        roster, progress = roster or SectionRoster(section), section_progress(section)
        viewer = CourseViewer(name)
        return flask.render_template('section.html', it={
            **team_values(form, viewer.taught),
            **assessment_values(assessment),
            # The version of the course of the section for the header of its page, None if it
            # cannot be loaded, with the average of the grades of its students
            'header_course': course,
            'average': section_average(section, course) if course else None,
            # The repos whose last pull the buttons below the header open, without section
            'whole_courses': viewer.whole_choices(),
            # The tables of the exercises and the concepts of the version of the course of the
            # section with the grades of its students (section_progress.py), None if that version
            # cannot be loaded
            'progress': progress,
            # The enrolled and invited students, in its Students tab (roster_controller.py)
            'roster': roster,
            # The form that opens the signature sheets of those students, in the same tab, and the
            # least signatures that it takes
            'signature_form': SignatureForm(formdata=None),
            'least_signatures': least_count(roster.rows),
            # Its assistants, in its Settings tab (assistant_controller.py)
            'assistants': SectionAssistant.of_section(section.id),
            # The tab that the server selects: the one of the form that was sent, or else
            # first_tab(). The script of the page selects the one of the URL instead, e.g. #settings
            # from the Edit icon of the home page
            'selected_tab': tab or first_tab(form.team, progress),
        }), 200, NO_STORE

def coordinator_page(form: SectionForm, assessment: AssessmentForm, tab: str | None):
    """ Show the page of a section to who coordinates its course without teaching it: its settings
    and its assessment, which are the ones of every section of the team, without its students nor
    their grades, and with its password only if it has no professors (sees_password) """
    section = form.team.section
    viewer = CourseViewer(section.course_name)
    return flask.render_template('section.html', it={
        **team_values(form, viewer.taught),
        **assessment_values(assessment),
        # They see the contents only if the repo is theirs
        'sees_course': viewer.find_section(section.id) is not None,
        'selected_tab': tab or 'settings',
    }), 200, NO_STORE

def assessment_values(assessment: AssessmentForm) -> dict:
    """ Return the values of the Assessment tab of the page of a section """
    owner = assessment.owner
    to_move = [section for section in owner.to_move() if section.is_shown()]
    return {
        # The form of the schemes of the section, its schemes as the page shows them, and the
        # schemes with a name that it may use instead
        'assessment': assessment,
        'scheme_fieldsets': SchemeFieldsets(assessment),
        'scheme_choices': choosable_roots(owner),
        'scheme_choice': SchemeChoiceForm(formdata=None),
        # The sections of the team that have another assessment, which take this one when the
        # coordinator applies it: their numbers and how many they are
        'to_move': { 'numbers': section_numbers(to_move), 'count': len(to_move) },
        # The ones without professors, whose students only get a grade from the exercises
        'self_taught': { 'numbers': section_numbers(owner.team.self_taught),
            'count': len(owner.team.self_taught) },
    }

def section_trees(sections: list) -> dict:
    """ Return the values of the tree of the scheme of each section (tree_values()), as {section
    id: values}, the same ones for the sections that share it """
    trees = { scheme: tree_values(scheme)
        for scheme in { section.assessment_scheme for section in sections } }
    return { section.id: trees[section.assessment_scheme] for section in sections }

def team_values(form: SectionForm, taught: list) -> dict:
    """ Return the values of the page of a section that everyone who opens it sees, given the
    sections of its course that they teach """
    section, sections = form.team.section, page_sections(form.team, taught)
    return {
        **form_values(form, section.course_name),
        'title': gettext('Section %(number)s of %(name)s', number=section.padded_number(),
            name=section.course_name),
        'section': section,
        'section_code': section_code(section),
        'team': form.team,
        # The numbers of all the sections that share the settings, and the ones that show another
        # repo, for the notes of the settings
        'team_numbers': section_numbers(form.team.shown_sections),
        'other_repos': other_repos(form.team),
        # The sections whose pages the buttons below the header open, with their labels
        'sections': sections,
        'section_labels': section_labels(sections),
    }

def page_sections(team: SectionTeam, taught: list) -> list:
    """ Return the sections whose pages the one of a section links: the given ones, of its course,
    that the user teaches, and for who coordinates it, the other ones of its team, the newest terms
    first, by their numbers """
    if not team.coordinates:
        return taught
    others = [section for section in team.shown_sections if section not in taught]
    by_number = sorted(taught + others, key=lambda section: (section.number, section.campus_code))
    return sorted(by_number, key=lambda section: (section.year, section.term), reverse=True)

def other_repos(team: SectionTeam) -> dict | None:
    """ Return which sections of the team show another repo than this one (numbers), and whether
    they will show this one when its settings are saved without changing it (is_shared), or None if
    all of them show the same one """
    course = team.section.course
    others = [section for section in team.shown_sections if section.course != course]
    return { 'numbers': section_numbers(others),
        'is_shared': bool(team.to_move(course)) } if others and team.coordinates else None

def first_tab(team: SectionTeam, progress: dict | None) -> str:
    """ Return the tab that the page of the section opens in: its settings until its professor, or
    who coordinates its course, saves them, and then the first one that it has. A section without a
    repo has no exercises """
    section = team.section
    if not section.configured and team.may_configure:
        return 'settings'
    if section.course is not None:
        return 'exercises'
    return 'others' if progress and progress['others'] else 'students'

def are_free(form: SectionForm, repo_course: RepoCourse, section: CourseSection,
        numbers: list) -> bool:
    """ Return whether no section of the course has the numbers in the year, term, and campus
    code of the given section, or add the error to the form """
    taken = taken_numbers(repo_course.name, section, numbers)
    if taken:
        form.number.errors = [*form.number.errors, ngettext('The course has another section'
            ' with the number %(numbers)s in the same year, term, and campus code, maybe of'
            ' another professor.',
            'The course has other sections with the numbers %(numbers)s in the same year,'
            ' term, and campus code, maybe of other professors.', len(taken),
            numbers=padded_numbers(taken))]
    return not taken

def finish_offer(repo_course: RepoCourse, sections: list):
    """ Log the sections where a professor offered their course, stored already, tell it, and
    go to the sections that they teach """
    for section in sections:
        log_event('section_create', { 'section_id': section.id, **section.values(),
            'commit': section.commit,
            'assessment_scheme': section.assessment_scheme.values() },
            course=repo_course.name, section_code=section_code(section))
    flask.flash(ngettext('Course %(name)s offered in section %(numbers)s.',
        'Course %(name)s offered in sections %(numbers)s.', len(sections),
        name=repo_course.name, numbers=padded_numbers([section.number
            for section in sections])), 'success')
    tell_drafts(repo_course)
    return flask.redirect(flask.url_for('get_index', _anchor='taught_courses'))

def new_section_page(form: SectionForm, repo_course: RepoCourse):
    """ Show the form of a new section of the course. It has the password that the professor wrote,
    if it comes back with errors, so the browser does not store the page """
    return flask.render_template('section.html', it={
        **form_values(form, repo_course.name),
        'title': gettext('Offer %(name)s in a new section', name=repo_course.name),
        'section': None,
        # The version that the students of the new section will see
        'commit': repo_course.commit,
    }), 200, NO_STORE

def form_values(form: SectionForm, name: str) -> dict:
    """ Return the values of the pages with the form of a section of the course of the given name,
    new or not """
    return {
        'user': flask.session.get('user'),
        'form': form,
        'course_name': name,
        # Weeks of each duration, and the days without lessons of each institution, so section.js
        # estimates the end and archive dates
        'weeks': DURATION_WEEKS,
        'max_units': MAX_SECTION_UNITS,
        'calendar': form_calendar(MIN_YEAR, MAX_YEAR),
        'breadcrumbs': [{ 'href': flask.url_for('get_index'), 'text': name }],
    }
