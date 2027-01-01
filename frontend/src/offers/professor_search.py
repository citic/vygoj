""" The search of the professors of a section that an academic unit offers, and of who coordinates
a course or a part of a study plan, while who manages the unit writes their names in its form
(static/js/admin/section-professors.js, course-coordinator.js). Only who has the role
of professor is found: the head of the unit gives it when they add somebody to the professors of the
unit (units/professor_controller.py). As the heads (units/head_search.py), the professors of other
institutions are found only by their whole email, but by the administrators. See "Sections of an
offer" in design/readme.adoc """
import collections
import re

import flask

from admin import with_role
from data_table import fold, fold_sql
from db import db
from units.academic_unit import AcademicUnit, branch, unit_tree
from units.head_search import (MAX_HEADS, answer_users, has_email, has_words, is_near,
    search_text)
from units.unit_access import UnitAccess
from units.unit_professor import FORMER_STATUSES, UnitProfessor
from users import User

def search_professors(text: str, unit: AcademicUnit, access: UnitAccess) -> list:
    """ Return the active professors with all the words of the text whom the logged user finds by
    their names (is_near()), and the one of that whole email, from any institution: first the one of
    that username or email, then the ones who work with the unit, or with one inside it, and then
    the others, by their full names. At most MAX_HEADS + 1, so the last one tells that there are
    more """
    unit_ids = [row.unit.id for row in branch(unit_tree(unit.institution()), unit)]
    works_here = db.exists().where(UnitProfessor.user_id == User.id,
        UnitProfessor.unit_id.in_(unit_ids), UnitProfessor.status.not_in(FORMER_STATUSES))
    rank = db.case((db.or_(User.username == text, has_email(text)), 0), (works_here, 1), else_=2)
    return db.session.scalars(db.select(User)
        .where(User.status == 'active', with_role('professor'),
            db.or_(db.and_(has_words(text), is_near(access)), has_email(text)))
        .order_by(rank, fold_sql(User.fullname), User.id).limit(MAX_HEADS + 1)).all()

def active_professors(user_ids) -> set:
    """ Return the ids of the given users who may teach a section """
    return { *db.session.scalars(db.select(User.id).where(User.id.in_(user_ids),
        User.status == 'active', with_role('professor'))) }

class ProfessorIndex:
    """ The active professors by their usernames, their emails, and the words of their names, to
    find many of them at once, the ones that a file names (offers/section_import.py). The ones whom
    the logged user does not find by their names (is_near()) are only by their emails """

    def __init__(self, access: UnitAccess):
        self.users, self.usernames, self.emails = {}, {}, {}
        # The ids of the users whose full name has each word
        self.words = collections.defaultdict(set)
        for user in db.session.execute(db.select(User.id, User.username, User.fullname, User.email,
                is_near(access).label('is_near'))
                .where(User.status == 'active', with_role('professor'))):
            if user.email:
                self.emails[user.email.lower()] = user
            if not user.is_near:
                continue
            self.users[user.id] = user
            self.usernames[user.username] = user
            for word in name_words(user.fullname):
                self.words[word].add(user.id)

    def find(self, text: str):
        """ Return the professor of the username or email, or the only one whose full name has all
        the words of the text, in any order, or None: a file never chooses between two people. It is
        a row with the columns that professor_view() needs """
        user = self.usernames.get(text) or self.emails.get(text.lower())
        words = name_words(text)
        if user is None and words:
            ids = set.intersection(*(self.words.get(word, set()) for word in words))
            user = self.users[ids.pop()] if len(ids) == 1 else None
        return user

def name_words(name: str) -> list:
    """ Return the words of the name of a person, in lowercase and without accents """
    return re.findall(r'\w+', fold(name))

def professor_view(user: User) -> dict:
    """ Return a professor for the list of the form, as {id, name, place}, where place tells them
    from others of the same name """
    return { 'id': user.id, 'name': user.fullname or user.username,
        'place': user.email or user.username }

def find_professors(model, item_id: int):
    """ Answer the professors that the text of the URL (?q=...) finds for the offer (PlanOffer) or
    study plan (StudyPlan) of the given id """
    access, item = UnitAccess(), model.find(item_id)
    if item is None:
        flask.abort(404)
    access.require(access.may_add(item.unit))
    text = search_text()
    users = search_professors(text, item.unit, access) if text else []
    return answer_users(list(map(professor_view, users[:MAX_HEADS])), len(users) > MAX_HEADS)
