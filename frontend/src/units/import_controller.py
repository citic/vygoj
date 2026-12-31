""" The import of academic units from a file (units/unit_import.py), in the page of the institutions
and in the one of an institution: an administrator, or the head of the institution, sends the file,
sees the tree that it leaves, with the new units and the ones that exist, or its errors, and
confirms it. Nothing is stored before """
import flask
from flask_babel import gettext, ngettext
from sqlalchemy.exc import IntegrityError

from db import db
from table_file import TableFileError, is_confirmed, sent_text
from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess
from units.unit_controller import UnitController
from units.unit_file import read_units
from units.unit_import import UnitImport

class ImportController:
    """ Imports the units of a file inside an institution, or as institutions """

    @staticmethod
    def import_units(unit_id: int = None):
        """ Show what the units of the file of the form change in the institution of the given id,
        or in the list of institutions without it, only for administrators, or store them if the
        user confirmed it (confirm=1), with the text of the file that the page showed """
        confirmed = is_confirmed()
        access = UnitAccess.for_change() if confirmed else UnitAccess()
        institution = None if unit_id is None else UnitController.find_institution(unit_id)
        access.require(access.configures(institution) if institution else access.is_admin)
        try:
            text, filename = sent_text('units')
            units = UnitImport(read_units(text, filename), institution)
        except TableFileError as error:
            flask.flash(str(error), 'error')
            return flask.redirect(ImportController.page_url(institution))
        # The units may have changed since the page showed them, so they are compared again
        if not confirmed or units.errors or not units.new_rows:
            return ImportController.render(units, text)
        try:
            units.store()
        except IntegrityError:
            # Names that the database reads as equal, but not Python
            db.session.rollback()
            flask.flash(gettext('Two units of the file have the same name in the same place, so'
                ' nothing was imported.'), 'error')
            return flask.redirect(ImportController.page_url(institution))
        count = len(units.new_rows)
        flask.flash(ngettext('%(num)d unit imported.', '%(num)d units imported.', count), 'success')
        return flask.redirect(ImportController.page_url(institution))

    @staticmethod
    def page_url(institution: AcademicUnit | None) -> str:
        """ Return the URL of the page where the units are imported """
        return (flask.url_for('get_institution', unit_id=institution.id) if institution
            else flask.url_for('get_institutions'))

    @staticmethod
    def render(units: UnitImport, text: str):
        """ Show the units of the file, and its errors, or the button that imports them """
        institution = units.institution
        breadcrumbs = [UnitController.institutions_link()]
        if institution:
            breadcrumbs.append(UnitController.institution_link(institution))
        return flask.render_template('unit_import.html', it={
            'title': (gettext('Import units of %(unit)s', unit=institution.full_name())
                if institution else gettext('Import institutions')),
            'user': flask.session.get('user'),
            'units': units,
            'text': text,
            'breadcrumbs': breadcrumbs,
            'back_url': ImportController.page_url(institution),
            'import_url': (flask.url_for('import_units', unit_id=institution.id) if institution
                else flask.url_for('import_institutions')),
        })
