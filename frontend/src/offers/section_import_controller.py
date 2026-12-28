""" The import of the sections of an offer of courses from a file (offers/section_import.py), for
who manages the unit: the page of the unit sends the file, the user sees the sections that the offer
would get, and what is left out, or the errors of the file, and confirms it. Nothing is stored
before """
import flask
from flask_babel import gettext, ngettext

from courses.offered_section import VIRTUALITIES
from offers.plan_offer import PlanOffer
from offers.section_import import SectionImport, read_sections
from table_file import TableFileError, is_confirmed, sent_text
from units.unit_change import find_for_change
from units.unit_controller import UnitController

class SectionImportController:
    """ Imports the sections of an offer """

    @staticmethod
    def import_sections(offer_id: int):
        """ Show the sections of the file of the form, or store the new ones in the offer of the
        given id if the user confirmed it (confirm=1), with the text of the file that the page
        showed """
        offer, _ = find_for_change(PlanOffer, offer_id)
        page_url = flask.url_for('get_unit', unit_id=offer.unit.id, offer=offer.id,
            _anchor='offered_courses')
        try:
            text = sent_text('sections')[0]
            sections = SectionImport(offer, read_sections(text))
            count = len(sections.new_sections)
            # The courses, sections, and professors may have changed since the page showed them
            if not is_confirmed() or sections.errors or not count:
                return SectionImportController.render(sections, text, page_url)
            if not sections.store():
                raise TableFileError(gettext('The sections could not be imported, because something'
                    ' changed meanwhile. Import the file again.'))
        except TableFileError as error:
            flask.flash(str(error), 'error')
            return flask.redirect(page_url)
        flask.flash(ngettext('%(num)d section imported.', '%(num)d sections imported.', count),
            'success')
        return flask.redirect(page_url)

    @staticmethod
    def render(sections: SectionImport, text: str, page_url: str):
        """ Show the sections of the file and the button that imports them, or its errors """
        offer = sections.offer
        return flask.render_template('section_import.html', it={
            'title': gettext('Import sections in offer %(offer)s of plan %(plan)s',
                offer=offer.term_name(), plan=offer.plan.code),
            'user': flask.session.get('user'),
            'offer': offer,
            'sections': sections,
            'virtualities': VIRTUALITIES,
            'text': text,
            'breadcrumbs': [UnitController.institutions_link(),
                UnitController.institution_link(offer.unit.institution()),
                { 'href': page_url, 'text': offer.unit.short_name() }],
            'back_url': page_url,
        })
