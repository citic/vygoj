""" What the requests that change the professors of an academic unit, its degrees, their study
plans, and the courses of these ones have in common: who may do it, and how they answer the errors
of their forms """
import flask
import flask_wtf

from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess

def find_for_change(model: type, item_id: int) -> tuple:
    """ Return the unit, professor, degree, study plan, or course of a plan of the given id, whose
    unit the user may change the professors and degrees of, and the access of the user, or stop the
    request with 404 if it does not exist, or with 403 if the user may not change it. The units are
    locked before (UnitAccess.for_change()), so two changes at once never share a code, leave two
    base units, nor exceed the limits. A change of a degree, of a plan, or of its courses renews the
    curriculum of the institution, so the courses take their concepts and requisites again """
    access = UnitAccess.for_change()
    item = find_allowed(model, item_id, access)
    if getattr(model, 'RULES_COURSES', False):
        item.unit.renew_curriculum()
    return item, access

def find_allowed(model: type, item_id: int, access: UnitAccess):
    """ Return the item of find_for_change() of the given id, without locking the units, or stop the
    request with 404 if it does not exist, or with 403 if the access does not let the user change
    it """
    item = model.find(item_id)
    if item is None:
        flask.abort(404)
    access.require(access.may_add(item if isinstance(item, AcademicUnit) else item.unit))
    return item

def refuse(errors: dict):
    """ Answer the errors of a form, as {name of the field: error} """
    return flask.jsonify(errors=errors), 400

def refuse_form(form: flask_wtf.FlaskForm):
    """ Answer the first error of each field of the form """
    return refuse({ name: errors[0] for name, errors in form.errors.items() })

def ask(question: str, values: dict):
    """ Answer a question that the user must accept before the change, whose script sends the form
    again with the given values too, {name of the field: value}, which tell what they accepted
    (static/js/floating-form.js) """
    return flask.jsonify(confirm={ 'question': question, 'values': values }), 409

def changed_values(old: dict, new: dict) -> dict:
    """ Return the values that changed for the activity log, as {name: [before, after]} """
    return { name: [value, new[name]] for name, value in old.items() if new[name] != value }
