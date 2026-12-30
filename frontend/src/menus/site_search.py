""" The search of the header of every page (#250): the courses, problems, pages, and academic units
whose names have the words that the user writes, without regard to case nor accents. It finds only
what the user may open now: the courses that they may enter (menus/course_menu.py), in the version
that the pages show them, without the drafts that they do not see, nor what has not opened for them
(courses/material_access.py). Visitors find only the units, which are public. See "Search of the
site" in design/readme.adoc """
import re
import typing

import vyg
from courses.course_contents import list_materials
from courses.course_controller import CourseController
from courses.course_viewer import hides_drafts
from courses.material_access import MaterialAccess
from courses.material_points import course_drafts
from data_table import MAX_QUERY_LENGTH, MAX_WORDS, fold
from forms import clean_line
from menus.course_menu import CourseItem, CourseMenu
from units.unit_search import find_units

# Fewest characters of a search, the same as in static/js/site-search.js. Fewer ones would find
# almost everything
MIN_SEARCH_LENGTH = 2
# Most results of each kind. The search tells when there are others
MAX_RESULTS = 8
# Most courses whose problems and pages a search reads, the first ones of the menu of courses
MAX_SEARCHED_COURSES = 50

class FoundCourse(typing.NamedTuple):
    """ A course that a search found """
    course: vyg.Course
    # What the user does in it, as the menu of courses tells it
    item: CourseItem

    def names(self) -> tuple:
        """ Return the texts that are the course when the user writes one of them whole """
        return self.course.name, self.course.title

class FoundMaterial(typing.NamedTuple):
    """ A problem or page that a search found """
    course: vyg.Course
    # Its number in the course page
    number: str
    material: vyg.Material

    def title(self) -> str:
        """ Return the title of the material, or the name of its folder or its own without one """
        return self.material.title or self.material.folder or self.material.name

    def names(self) -> tuple:
        """ Return the texts that are the material when the user writes one of them whole """
        return (self.title(),)

    def context(self) -> str:
        """ Return the texts of what contains the material: its course and its sections, whose words
        help to find it, e.g. ci0117 barrier """
        texts, parent = [self.course.name], self.material.get_parent()
        while parent is not None:
            texts.append(parent.title)
            parent = parent.get_parent()
        return ' '.join(texts)

class SiteSearch:
    """ What the text that a user or a visitor wrote finds """

    def __init__(self, text: str, user_id: int | None):
        """ Search the text for the logged user of the given id, or for a visitor, without id. A
        text that is too short finds nothing """
        text = clean_line(text)[:MAX_QUERY_LENGTH]
        self.words = fold(text).split()[:MAX_WORDS] if len(text) >= MIN_SEARCH_LENGTH else []
        courses, materials = self.search_courses(user_id) if self.words and user_id else ([], [])
        self.courses = self.first_exact(courses)
        self.problems = self.first_exact([found for found in materials
            if found.material.type == 'problem'])
        self.pages = self.first_exact([found for found in materials
            if found.material.type == 'page'])
        self.units = find_units(self.words, MAX_RESULTS + 1) if self.words else []

    def search_courses(self, user_id: int) -> tuple:
        """ Return the courses that the text finds (FoundCourse), and the problems and pages of any
        course (FoundMaterial), in the order of the menu of courses. An administrator also finds the
        courses out of their menu, by the words of their codes """
        menu = CourseMenu(user_id)
        courses, materials = [], []
        for item in menu.ordered()[:MAX_SEARCHED_COURSES] + menu.others_named(self.words):
            course, section, code = CourseController.find_section_version(item.name)
            if not course:
                continue
            name = fold(f'{course.name} {course.title}')
            if all(word in name for word in self.words):
                courses.append(FoundCourse(course, item))
            materials.extend(self.search_materials(course, section, code))
        return courses, materials

    def search_materials(self, course: vyg.Course, section, code: str) -> list:
        """ Return the problems and pages of the course that the text finds, in the version of the
        section, or of the last pull (None), that the user, whose solutions are in the section of
        the given code, sees, without the ones that they may not open now """
        found = [found for found in (FoundMaterial(course, number, material)
            for number, material in list_materials(course.contents)) if self.finds(found)]
        if not found:
            return []
        hidden = MaterialAccess(found[0].material, section, code).unopened()
        if hides_drafts(course, code):
            hidden |= course_drafts(course)
        return [material for material in found if material.material.name not in hidden]

    def finds(self, found: FoundMaterial) -> bool:
        """ Return whether the title of the material has some word of the text, or some word is its
        number, and what contains it has the other ones """
        title = fold(found.title())
        others = [word for word in self.words if word not in title and word != found.number]
        if len(others) == len(self.words):
            return False
        context = fold(found.context()) if others else ''
        return all(word in context for word in others)

    def first_exact(self, results: list) -> list:
        """ Return the results with the ones whose name is the whole text first. The sort keeps the
        order of the others """
        text = ' '.join(self.words)
        return sorted(results, key=lambda found: text not in map(fold, found.names()))

    def groups(self) -> dict:
        """ Return the first MAX_RESULTS results of each kind, as {kind: results} """
        return { kind: getattr(self, kind)[:MAX_RESULTS]
            for kind in ('courses', 'problems', 'pages', 'units') }

    def has_more(self) -> bool:
        """ Return whether groups() leaves out results of some kind """
        return any(len(results) > MAX_RESULTS
            for results in (self.courses, self.problems, self.pages, self.units))

    def pieces(self, text: str) -> list:
        """ Return the text split where it has the words of the search, as (piece, whether it is one
        of them), so the page marks them """
        # One character for each one of the text, so the positions are the same ones. The longest
        # words go first, so e.g. sum does not hide summary
        folded = ''.join(fold(character)[0] for character in text)
        pattern = '|'.join(re.escape(word) for word in sorted(self.words, key=len, reverse=True))
        pieces, end = [], 0
        for match in re.finditer(pattern, folded) if pattern else ():
            pieces += [(text[end:match.start()], False), (text[match.start():match.end()], True)]
            end = match.end()
        return [(piece, found) for piece, found in [*pieces, (text[end:], False)] if piece]
