""" Changes of the calendar of an institution (units/institution_calendar.py) by administrators and
its head, in its page. The calendar moves the dates of the contents of its sections, so they first
see the ones that change, and confirm them. See "Calendar of an institution" in
design/readme.adoc """

import flask
from flask_babel import gettext

from activity_log import log_event
from courses.calendar_changes import calendar_changes
from courses.scheme_tree import section_label
from db import db
from units.academic_unit import AcademicUnit
from units.calendar_form import CalendarForm
from units.institution_calendar import InstitutionCalendar
from units.unit_access import UnitAccess
from units.unit_controller import UnitController

class CalendarController:
    """ Stores the calendar of an institution """

    @staticmethod
    def save(unit_id: int):
        """ Store the calendar of the form of the institution of the given id, confirmed first
        (confirm=1) if dates of its sections change. The page of the confirmation may go back to
        the form with its values (edit) """
        # The calendar that is compared is the one replaced, since the units are locked
        access = UnitAccess.for_change()
        institution = UnitController.find_institution(unit_id)
        access.require(access.configures(institution))
        form = CalendarForm()
        if not form.validate_on_submit() or 'edit' in flask.request.form:
            return UnitController.show_institution(institution, form, access)
        calendar = form.calendar()
        if flask.request.form.get('confirm') != '1':
            changes = calendar_changes(institution, calendar)
            if changes.sections or changes.others:
                return CalendarController.confirm(institution, calendar, changes)
        CalendarController.store(institution, calendar)
        flask.flash(gettext('Calendar of %(unit)s saved.', unit=institution.full_name()),
            'success')
        return flask.redirect(flask.url_for('get_institution', unit_id=institution.id,
            _anchor='calendar'))

    @staticmethod
    def store(institution: AcademicUnit, calendar: InstitutionCalendar):
        """ Store the calendar of the institution and log what changed, if anything did """
        old = InstitutionCalendar.of_unit(institution).values()
        new = calendar.values()
        if new == old:
            return
        calendar.store_in(institution)
        db.session.commit()
        # Only the breaks that were removed and added: a changed one is in both lists
        changes = { 'skips_holy_week': [old['skips_holy_week'], new['skips_holy_week']],
            'breaks': [[item for item in old['breaks'] if item not in new['breaks']],
                [item for item in new['breaks'] if item not in old['breaks']]] }
        log_event('academic_unit', { 'action': 'calendar', 'unit_id': institution.id,
            'changes': { name: values for name, values in changes.items()
                if values[0] != values[1] } })

    @staticmethod
    def confirm(institution: AcademicUnit, calendar: InstitutionCalendar, changes):
        """ Ask the user to confirm the calendar, with what changes in the sections of the
        institution (CalendarChanges) """
        sections = [{ 'label': section_label(change.section), 'dates': change.dates,
            'reopened': change.reopened } for change in changes.sections]
        return flask.render_template('calendar_update.html', it={
            'title': gettext('Calendar of %(unit)s', unit=institution.full_name()),
            'user': flask.session.get('user'),
            'institution': institution,
            'calendar': calendar.values(),
            'sections': sections,
            'reopened': [section for section in sections if section['reopened']],
            'others': changes.others,
            'breadcrumbs': [UnitController.institutions_link(),
                UnitController.institution_link(institution)],
        })
