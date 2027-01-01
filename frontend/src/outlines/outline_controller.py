""" The outlines of the courses for everybody, in their printable pages, and for who manages the
unit that teaches them, who publishes and withdraws them from the page of a study plan. See "Course
outlines" in design/readme.adoc """
import datetime

import flask
import flask_wtf
import wtforms
from flask_babel import get_locale, gettext, lazy_gettext, ngettext
from wtforms import validators

from activity_log import log_event
from courses.course_section import TERMS
from courses.section_calendar import today
from db import db
from degrees.degree import MAX_START_YEAR, MIN_START_YEAR, StudyPlan
from degrees.plan_course import PlanCourse
from forms import choices
from outlines.course_outline import CourseOutline, term_day
from outlines.linked_map import linked_outline_map, plan_items_of
from outlines.map_change import OutlineChange
from outlines.outline_content import MAX_LISTED, listed, outline_warnings
from outlines.outline_page import OutlineText
from units.unit_access import UnitAccess
from units.unit_change import find_for_change
from units.unit_logo import logo_src, logo_unit
from units.unit_viewer import UnitViewer

class PublishForm(flask_wtf.FlaskForm):
    """ The term from which the chosen outlines are in force """
    start_year = wtforms.IntegerField(lazy_gettext('In force since'), id='outline_start_year',
        validators=[validators.InputRequired(),
            validators.NumberRange(MIN_START_YEAR, MAX_START_YEAR)])
    start_term = wtforms.SelectField(lazy_gettext('Term'), id='outline_start_term', default='',
        choices=choices([('', lazy_gettext('No term')), *((term, term) for term in TERMS)]))

class OutlineController:
    """ Shows, publishes, and withdraws the outlines of the courses """

    @staticmethod
    def get_outline(outline_id: int):
        """ Show the outline of the given id, with the credits and requisites that its course has in
        the study plan of the URL (?plan=<id>), or else in the one in force. Only who manages the
        unit of the course sees one that is not published, and only they and the professors of the
        unit, what it lacks """
        outline = CourseOutline.find(outline_id)
        if outline is None:
            flask.abort(404)
        can_edit = UnitAccess(is_public=True).may_add(outline.unit)
        if not outline.is_published and not can_edit:
            flask.abort(404)
        item, course = OutlineController.chosen_item(outline), outline.course
        concept_map = linked_outline_map(outline, max(outline.start_date() or today(), today()))
        # The professors of the unit also know what it lacks, since they prepare the courses with it
        sees_warnings = can_edit or UnitViewer(outline.unit).works_here
        institution = outline.unit.institution()
        unit_logo = logo_unit(outline.unit)
        return flask.render_template('outline.html', it={
            # Browsers suggest it as the name of the PDF file
            'title': gettext('Outline of %(course)s', course=f'{course.code} {course.name}'),
            'user': flask.session.get('user'),
            'outline': outline,
            'course': course,
            'item': item,
            'text': OutlineText(outline.content, concept_map),
            'institution': institution,
            'institution_logo': institution if logo_src(institution) else None,
            # The one of the institution has its own place
            'unit_logo': unit_logo if unit_logo is not institution else None,
            # The units that contain the one that teaches the course, and it, but the institution
            'units': outline.unit.path()[1:],
            'warnings': outline_warnings(outline.content, str(get_locale()), concept_map)
                if sees_warnings else [],
            'breadcrumbs': [{ 'href': flask.url_for('get_unit', unit_id=item.plan.unit.id,
                plan=item.plan.id, _anchor='curriculum') if item else flask.url_for('get_unit',
                unit_id=outline.unit.id), 'text': outline.unit.short_name() }],
        })

    @staticmethod
    def chosen_item(outline: CourseOutline) -> PlanCourse | None:
        """ Return the place of the course in the plan of the URL, or stop the request with 404 if
        it is not in it or the user does not see it, or else in the plan in force, or None if no
        plan that everybody sees has the course """
        items = plan_items_of([outline.course_id], today())[outline.course_id]
        if 'plan' not in flask.request.args:
            return next((item for item in items if item.plan.start_date()), None)
        plan_id = flask.request.args.get('plan', type=int)
        item = next((item for item in items if item.plan_id == plan_id), None)
        if item is None or not UnitViewer(item.plan.unit).sees_plan(item.plan):
            flask.abort(404)
        return item

    # Changes --------------------------------------------------------------------------------------

    @staticmethod
    def publish(plan_id: int):
        """ Publish the chosen outlines of the courses of the plan of the given id, from the term of
        the form. One that started in the same term is replaced """
        plan, access = find_for_change(StudyPlan, plan_id)
        form = PublishForm()
        chosen = set(flask.request.form.getlist('outline_id', type=int))
        rows = [row for row in outline_rows(plan, access) if row.draft and row.draft.id in chosen]
        if not form.validate_on_submit():
            flask.flash(next(iter(form.errors.values()))[0], 'error')
        elif not rows:
            flask.flash(gettext('Choose the outlines to publish.'), 'error')
        else:
            year, term = form.start_year.data, form.start_term.data
            if OutlineController.change(plan, [row.course.id for row in rows], term_day(year, term),
                    lambda: [row.publish(year, term) for row in rows]):
                flask.flash(ngettext('%(num)d outline published.', '%(num)d outlines published.',
                    len(rows)), 'success')
        return flask.redirect(outlines_url(plan))

    @staticmethod
    def withdraw(plan_id: int):
        """ Withdraw the outline of the form, of a course of the plan of the given id: nobody else
        sees it, and who manages the unit may publish it again """
        plan, access = find_for_change(StudyPlan, plan_id)
        outline_id = flask.request.form.get('outline_id', type=int)
        row, outline = next(((row, outline) for row in outline_rows(plan, access)
            for outline in row.published if outline.id == outline_id), (None, None))
        if outline is None:
            flask.abort(404)
        code = row.course.code
        if OutlineController.change(plan, [row.course.id], outline.start_date(),
                lambda: [row.withdraw(outline)]):
            flask.flash(gettext('The outline of %(course)s was withdrawn.', course=code), 'success')
        return flask.redirect(outlines_url(plan))

    @staticmethod
    def change(plan: StudyPlan, course_ids: list, date: datetime.date, apply) -> bool:
        """ Change the published outlines of the courses, which are in force from the date on, with
        apply(), which returns the events of the changes, and return True, or change nothing, and
        tell the user why, if the sections would lose concepts that they assessed """
        change = OutlineChange(plan.degree.institution_id, course_ids, date)
        events = apply()
        # The courses loaded before have the outlines of before
        plan.unit.renew_curriculum()
        db.session.flush()
        lost = change.lost_concepts()
        if lost:
            db.session.rollback()
            flask.flash(gettext('Nothing was changed, because these sections have assessments of'
                ' concepts that they would lose: %(sections)s. Load an outline with them, or'
                ' publish it from a later term.', sections='; '.join(f'{section} ({listed(names)})'
                for section, names in list(lost.items())[:MAX_LISTED])), 'error')
            return False
        db.session.commit()
        for event in events:
            log_event('course_outline', event)
        change.store_grades()
        return True

class OutlineRow:
    """ A course of a study plan with its outlines, for who manages the unit that teaches it """

    def __init__(self, item: PlanCourse, versions: list):
        """ versions are the outlines of the course, as CourseOutline.of_courses() """
        self.course = item.course
        # The one that is not published, if any, and the other ones, from the last one that starts
        self.draft = next((outline for outline in versions if not outline.is_published), None)
        self.published = [outline for outline in versions if outline.is_published]
        # The one that is in force today, if any
        self.current = next((outline for outline in self.published
            if outline.start_date() <= today()), None)

    def publish(self, year: int, term: str) -> dict:
        """ Publish the outline that is not published yet, from the term of the year, instead of
        the one that started in it, if any. Return the event of the change for the activity log """
        event = { 'action': 'publish', 'outline_id': self.draft.id, 'code': self.course.code,
            'start_year': year, 'start_term': term }
        replaced = next((outline for outline in self.published if outline.start_year == year
            and outline.start_term == term), None)
        if replaced:
            event['replaced_outline_id'] = replaced.id
            db.session.delete(replaced)
            # Before the other one takes its term, which is unique
            db.session.flush()
        self.draft.start_year, self.draft.start_term = year, term
        return event

    def withdraw(self, outline: CourseOutline) -> dict:
        """ Withdraw the published outline, which becomes the one that is not published, or is
        deleted if the course has another one, since it has one at most. Return the event of the
        change for the activity log """
        event = { 'action': 'withdraw', 'outline_id': outline.id, 'code': self.course.code,
            'start_year': outline.start_year, 'start_term': outline.start_term,
            'deleted': self.draft is not None }
        if self.draft:
            db.session.delete(outline)
        else:
            outline.start_year, outline.start_term = None, ''
        return event

    def warning_count(self) -> int:
        """ Return how many things the outline that is not published lacks """
        return len(outline_warnings(self.draft.content, str(get_locale()))) if self.draft else 0

def outlines_url(plan: StudyPlan) -> str:
    """ Return the address of the outlines of the courses of the plan, in the page of its unit """
    return flask.url_for('get_unit', unit_id=plan.unit.id, plan=plan.id, _anchor='outlines')

def outline_rows(plan: StudyPlan, access: UnitAccess) -> list:
    """ Return the courses of the plan whose outlines the user manages, and have some, OutlineRow[],
    in the order of the plan """
    items = {}
    for item in sorted(plan.courses, key=lambda item: (item.term is None, item.term or 0,
            item.position)):
        # A course is several times in the plan if only some emphases have it
        if item.course and item.course.may_change(access):
            items.setdefault(item.course_id, item)
    versions = CourseOutline.of_courses(list(items))
    return [OutlineRow(item, versions[course_id]) for course_id, item in items.items()
        if versions[course_id]]
