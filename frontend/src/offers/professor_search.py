""" The search of the professors of a section that an academic unit offers, while who manages the
unit writes their names in its form (static/js/admin/section-professors.js). Only who has the role
of professor is found: the head of the unit gives it when they add somebody to the professors of the
unit (units/professor_controller.py). See "Sections of an offer" in design/readme.adoc """
import flask

from admin import with_role
from data_table import fold_sql
from db import db
from offers.plan_offer import PlanOffer
from units.academic_unit import AcademicUnit, branch, unit_tree
from units.head_search import MAX_HEADS, answer_users, has_email, has_words, search_text
from units.unit_access import UnitAccess
from units.unit_professor import FORMER_STATUSES, UnitProfessor
from users import User

def search_professors(text: str, unit: AcademicUnit) -> list:
    """ Return the active professors with all the words of the text, first the one of that username
    or email, then the ones who work with the unit, or with one inside it, and then the others, by
    their full names. At most MAX_HEADS + 1, so the last one tells that there are more """
    unit_ids = [row.unit.id for row in branch(unit_tree(unit.institution()), unit)]
    works_here = db.exists().where(UnitProfessor.user_id == User.id,
        UnitProfessor.unit_id.in_(unit_ids), UnitProfessor.status.not_in(FORMER_STATUSES))
    rank = db.case((db.or_(User.username == text, has_email(text)), 0), (works_here, 1), else_=2)
    return db.session.scalars(db.select(User)
        .where(User.status == 'active', with_role('professor'), has_words(text))
        .order_by(rank, fold_sql(User.fullname), User.id).limit(MAX_HEADS + 1)).all()

def active_professors(user_ids) -> set:
    """ Return the ids of the given users who may teach a section """
    return { *db.session.scalars(db.select(User.id).where(User.id.in_(user_ids),
        User.status == 'active', with_role('professor'))) }

def professor_view(user: User) -> dict:
    """ Return a professor for the list of the form, as {id, name, place}, where place tells them
    from others of the same name """
    return { 'id': user.id, 'name': user.fullname or user.username,
        'place': user.email or user.username }

def find_professors(offer_id: int):
    """ Answer the professors that the text of the URL (?q=...) finds for the offer of the given
    id """
    access, offer = UnitAccess(), PlanOffer.find(offer_id)
    if offer is None:
        flask.abort(404)
    access.require(access.may_add(offer.unit))
    text = search_text()
    users = search_professors(text, offer.unit) if text else []
    return answer_users(list(map(professor_view, users[:MAX_HEADS])), len(users) > MAX_HEADS)
