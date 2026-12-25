""" The search of the academic units that offer a section, while its professor writes their names or
acronyms in the form of the section (static/js/section/section-units.js). See "Sections" in
design/readme.adoc """
import flask

from data_table import fold
from forms import clean_line
from units.academic_unit import MAX_NAME_LENGTH, AcademicUnit, unit_tree
from users import has_role

# Most units that a search answers
MAX_FOUND = 10

def search_units(institution: AcademicUnit, text: str) -> list:
    """ Return the units inside the institution, at any level, with all the words of the text in
    their name or acronym, without regard to case nor accents: first the ones with that whole name
    or acronym, and then the others in the order of the tree """
    text = fold(text)
    words = text.split()
    found = []
    for unit, level in unit_tree(institution):
        # The full name has the name and the acronym, e.g. Escuela de Computación (ECCI)
        full_name = fold(unit.full_name())
        if level and words and all(word in full_name for word in words):
            exact = text in (full_name, fold(unit.name), fold(unit.acronym or ''))
            found.append((not exact, unit))
    # The sort is stable, so it keeps the order of the tree
    return [unit for _, unit in sorted(found, key=lambda item: item[0])]

class UnitSearchController:
    """ Answers the searches of the units of the form of a section """

    @staticmethod
    def find_units():
        """ Answer the units of the institution of the URL (?institution=<id>) that its text
        (?q=...) finds, as JSON: {units: [{id, name, place}], more}, where place has the names of
        the units that contain each one, and more tells whether there are others. Only for
        professors, who offer the sections """
        if not has_role('professor'):
            flask.abort(403)
        institution = AcademicUnit.find(flask.request.args.get('institution', type=int))
        if institution is None or institution.parent_id is not None:
            flask.abort(404)
        text = clean_line(flask.request.args.get('q', ''))[:MAX_NAME_LENGTH]
        units = search_units(institution, text)
        return flask.jsonify(more=len(units) > MAX_FOUND, units=[{ 'id': unit.id,
            'name': unit.full_name(), 'place': unit.place_name() } for unit in units[:MAX_FOUND]])
