""" The search of academic units while the user writes their names or acronyms: the ones that offer
a section, in its form (static/js/section/section-units.js), and the one that teaches a course of
a study plan (degrees/curriculum_controller.py). See "Search of the units of a section" in
design/readme.adoc """
import flask

from data_table import fold
from forms import clean_line
from units.academic_unit import MAX_NAME_LENGTH, AcademicUnit, unit_tree
from users import has_role

# Most units that a search answers
MAX_FOUND = 10

def search_units(institution: AcademicUnit, text: str, with_institution: bool = False) -> list:
    """ Return the units inside the institution, at any level, and maybe the institution too, with
    all the words of the text in their name, acronym, or course prefixes, without regard to case nor
    accents: first the ones with any of them whole, and then the others in the order of the
    tree """
    text = fold(text)
    words = text.split()
    found = []
    for unit, level in unit_tree(institution):
        # The full name has the name and the acronym, e.g. Escuela de Computación (ECCI)
        full_name, prefixes = fold(unit.full_name()), fold(' '.join(unit.course_prefixes)).split()
        found_text = ' '.join([full_name, *prefixes])
        if (level or with_institution) and words and all(word in found_text for word in words):
            exact = text in (full_name, fold(unit.name), fold(unit.acronym or ''), *prefixes)
            found.append((not exact, unit))
    # The sort is stable, so it keeps the order of the tree
    return [unit for _, unit in sorted(found, key=lambda item: item[0])]

def units_json(units: list):
    """ Answer the units that a search found as JSON: {units: [{id, name, place}], more}, where
    place has the names of the units that contain each one, and more tells whether there are
    others """
    return flask.jsonify(more=len(units) > MAX_FOUND, units=[{ 'id': unit.id,
        'name': unit.full_name(), 'place': unit.place_name() } for unit in units[:MAX_FOUND]])

class UnitSearchController:
    """ Answers the searches of the units of the form of a section """

    @staticmethod
    def find_units():
        """ Answer the units of the institution of the URL (?institution=<id>) that its text
        (?q=...) finds, as units_json(). Only for professors, who offer the sections """
        if not has_role('professor'):
            flask.abort(403)
        institution = AcademicUnit.find(flask.request.args.get('institution', type=int))
        if institution is None or institution.parent_id is not None:
            flask.abort(404)
        text = clean_line(flask.request.args.get('q', ''))[:MAX_NAME_LENGTH]
        return units_json(search_units(institution, text))
