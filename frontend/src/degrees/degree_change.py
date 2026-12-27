""" What the requests that change the degrees, their study plans, and the courses of these ones have
in common: who may do it, and how they answer the errors of their forms """
import flask
import flask_wtf

from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess

def find_for_change(model: type, item_id: int) -> tuple:
    """ Return the unit, degree, study plan, or course of a plan of the given id, whose unit the
    user may change the degrees of, and the access of the user, or stop the request with 404 if it
    does not exist, or with 403 if the user may not change it. The units are locked before
    (UnitAccess.for_change()), so two changes at once never share a code nor exceed the limits """
    access = UnitAccess.for_change()
    item = model.find(item_id)
    if item is None:
        flask.abort(404)
    access.require(access.may_add(item if isinstance(item, AcademicUnit) else item.unit))
    return item, access

def refuse(errors: dict):
    """ Answer the errors of a form, as {name of the field: error} """
    return flask.jsonify(errors=errors), 400

def refuse_form(form: flask_wtf.FlaskForm):
    """ Answer the first error of each field of the form """
    return refuse({ name: errors[0] for name, errors in form.errors.items() })

def changed_values(old: dict, new: dict) -> dict:
    """ Return the values that changed for the activity log, as {name: [before, after]} """
    return { name: [value, new[name]] for name, value in old.items() if new[name] != value }
