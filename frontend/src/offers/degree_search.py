""" The careers that a section of an offer may be reserved for (#260), usually because their units
pay for it, e.g. a section of a service course: the ones that have its course in a study plan. Who
manages the unit finds them by their names in the form of the section
(static/js/admin/reserved-degrees.js). See "Reserved sections" in design/readme.adoc """
import flask

from courses.course_section import CourseSection
from data_table import fold
from db import db
from degrees.degree import DEGREE_LEVELS, Degree
from degrees.plan_course import InstitutionCourse
from degrees.service_courses import career_courses
from offers.offered_course import offered_courses
from offers.plan_offer import PlanOffer
from units.head_search import search_text
from units.unit_access import UnitAccess

# Most degrees that a search answers
MAX_FOUND = 10

def careers_with(course: InstitutionCourse) -> list:
    """ Return the careers of the institution, of any unit, that have the course in a study plan
    that is, or will be, in force, by the names of their units """
    return list(dict.fromkeys(career.plan.degree for career in career_courses([course])))

def reservable_degrees(section: CourseSection) -> list:
    """ Return the careers that the section may be reserved for. The complementary and free courses
    are of no career """
    return [] if section.is_extracurricular \
        else careers_with(db.session.get(InstitutionCourse, section.offered_course_id))

def find_degrees(degree_ids: list) -> list:
    """ Return the degrees of the given ids, which exist """
    return [Degree.find(degree_id) for degree_id in degree_ids]

def degree_view(degree: Degree) -> dict:
    """ Return a degree for the list of the form, as {id, name, place}, where place tells it from
    others of the same name """
    return { 'id': degree.id, 'name': degree.full_name(),
        'place': f'{DEGREE_LEVELS[degree.level]}, {degree.unit.name}' }

def find_reservable_degrees(offer_id: int):
    """ Answer the careers that have the course of the URL (?course=<id>), one of the offer of the
    given id, and all the words of its text (?q=...) in their code or title, first the ones that
    start with it, e.g. with its code, as JSON: {degrees: [{id, name, place}], more}, where more
    tells whether there are others """
    access, offer = UnitAccess(), PlanOffer.find(offer_id)
    if offer is None:
        flask.abort(404)
    access.require(access.may_add(offer.unit))
    course_id = flask.request.args.get('course', type=int)
    course = next((offered.course for offered in offered_courses(offer)
        if offered.course.id == course_id), None)
    if course is None or offer.is_extracurricular:
        flask.abort(404)
    text = fold(search_text()).strip()
    found = [view for view in map(degree_view, careers_with(course)) if text
        and all(word in fold(view['name']) for word in text.split())]
    found.sort(key=lambda view: not fold(view['name']).startswith(text))
    return flask.jsonify(degrees=found[:MAX_FOUND], more=len(found) > MAX_FOUND)
