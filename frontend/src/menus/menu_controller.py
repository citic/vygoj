""" The requests of the menus of courses, units, and deadlines of the header of every page (#250),
which static/js/header-menus.js sends: the list of each one, an HTML fragment, when it opens, so the
pages make no queries for them, the stars that the user gives in them, and how many deadlines are
near, which static/js/deadline-count.js asks for from time to time. Also what the search of the
header finds, for static/js/site-search.js. See "Menus of courses and units", "Menu of deadlines",
and "Search of the site" in design/readme.adoc """
import flask
from flask_babel import gettext

from menus.course_menu import CourseMenu
from menus.deadline_menu import DeadlineMenu
from menus.site_search import SiteSearch
from menus.star import MAX_STARS, Star
from menus.unit_menu import UnitMenu
from units.academic_unit import AcademicUnit
from users import User

# The lists are private, and change with each visit
LIST_HEADERS = { 'Cache-Control': 'no-store' }

class MenuController:
    """ Answers the menus of the header of the logged user, or of a visitor """

    @staticmethod
    def get_courses():
        """ Return the list of the menu of courses, only for logged users """
        user_id = User.logged_id()
        if user_id is None:
            return session_ended()
        return flask.render_template('course_menu.html', it={
            'courses': CourseMenu(user_id).rows() }), 200, LIST_HEADERS

    @staticmethod
    def get_units():
        """ Return the lists of the menu of units, also for visitors """
        return flask.render_template('unit_menu.html', it={
            'menu': UnitMenu(User.logged_id()) }), 200, LIST_HEADERS

    @staticmethod
    def get_deadlines():
        """ Return the list of the menu of deadlines, only for logged users """
        user_id = User.logged_id()
        if user_id is None:
            return session_ended()
        return flask.render_template('deadline_menu.html', it={
            'menu': DeadlineMenu(user_id) }), 200, LIST_HEADERS

    @staticmethod
    def count_deadlines():
        """ Return how many deadlines of the logged user are near, as JSON """
        user_id = User.logged_id()
        if user_id is None:
            return session_ended()
        return flask.jsonify({ 'count': DeadlineMenu(user_id).count() }), 200, LIST_HEADERS

    @staticmethod
    def search():
        """ Return what the text of the URL (?q=...) finds, also for visitors """
        return flask.render_template('site_search.html', it={
            'search': SiteSearch(flask.request.args.get('q', ''), User.logged_id()) }), \
            200, LIST_HEADERS

    @staticmethod
    def star_course(name: str):
        """ Give a star to the course of the given name, or take it. A course that the user may not
        enter answers as one that does not exist, but its star may be taken """
        user_id = User.logged_id()
        if user_id is None:
            return session_ended()
        menu = CourseMenu(user_id)
        return save_star(user_id, name in menu.items, menu.starred(), course_name=name)

    @staticmethod
    def star_unit(unit_id: int):
        """ Give a star to the unit of the given id, or take it """
        user_id = User.logged_id()
        if user_id is None:
            return session_ended()
        if AcademicUnit.find(unit_id) is None:
            flask.abort(404)
        return save_star(user_id, True, Star.unit_ids(user_id), unit_id=unit_id)

def save_star(user_id: int, may_open: bool, starred: set, **item):
    """ Give a star of the user to the item (Star.add()), if they may open it, or take it, as the
    form of the request tells (starred, true or false), given the names or ids of the ones with a
    star of its menu, which are at most MAX_STARS """
    value = flask.request.form.get('starred')
    if value not in ('true', 'false'):
        flask.abort(400)
    if value == 'false':
        Star.remove(user_id, **item)
        return '', 204
    if not may_open:
        flask.abort(404)
    if len(starred - set(item.values())) >= MAX_STARS:
        return flask.jsonify({ 'error': gettext('Only %(count)s of them may have a star. Take it '
            'from another one first.', count=MAX_STARS) }), 409
    Star.add(user_id, **item)
    return '', 204

def session_ended():
    """ Return the answer to a menu of a page whose session ended """
    return flask.jsonify({ 'error': gettext('Your session ended.') }), 401
