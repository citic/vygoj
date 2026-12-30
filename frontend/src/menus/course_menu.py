""" The courses of the menu of the header (#250): the ones that the logged user takes, teaches, or
prepares, and, for an administrator, also the other ones that they visit, by how much they visit
them lately. The ones with a star go first (menus/star.py). It has only courses that the user may
enter now, whatever they visited or gave a star to before. See "Menus of courses and units" in
design/readme.adoc """
import collections
import functools
import typing

from flask_babel import ngettext

import vyg
from courses.course_controller import CourseController
from courses.course_section import CourseSection, current_section, section_labels
from courses.repo_course import RepoCourse
from courses.student_sections import StudentSections
from daily_activity import DailyActivity
from data_table import text_match
from db import db
from menus.star import Star
from users import has_role

# Most courses that the menu shows, at least as many as stars (MAX_STARS), which are all shown
MAX_COURSES = 10

class CourseItem(typing.NamedTuple):
    """ A course that the user may enter, as the menu shows it """
    name: str
    # What the user does in it: a key of the icons of templates/course_menu.html
    role: str
    # The sections of the user that the menu tells, none for a prepared course
    sections: list
    # The row of the course in the repo that the menu takes its title from, or None for the one of
    # the last of its sections
    repo_course: RepoCourse | None = None

    def is_current(self) -> bool:
        """ Return whether one of the sections has not ended """
        return any(not section.has_ended() for section in self.sections)

    def load(self) -> vyg.Course | None:
        """ Return the course, in the version that has its title, or None if it cannot be loaded """
        if self.repo_course is not None:
            return CourseController.load_course(self.repo_course)
        return CourseController.section_course(current_section(self.sections))

    def places(self) -> list:
        """ Return the sections of the item as texts, one for the ones of each term, e.g. Sections
        001, 002, 2026-III """
        labels = section_labels(self.sections)
        terms = collections.defaultdict(list)
        for section in self.sections:
            terms[section.period()].append(labels[section.id])
        return [', '.join(filter(None, (ngettext('Section %(numbers)s', 'Sections %(numbers)s',
            len(numbers), numbers=', '.join(numbers)), period)))
            for period, numbers in terms.items()]

class CourseMenu:
    """ The courses that the logged user may enter """

    def __init__(self, user_id: int):
        self.user_id = user_id
        self.stars = Star.course_names(user_id)
        self.weights = DailyActivity.course_weights(user_id)

    @functools.cached_property
    def items(self) -> dict:
        """ The items of the courses, as {name: CourseItem}, each name once, by what the page of the
        course shows to the user (CourseController.course_view()): who teaches it and took it before
        sees it as its professor, and who takes it, as its student """
        is_professor = has_role('professor')
        # An administrator may enter every course, and the menu has only the ones that they visited
        # lately or gave a star to
        items = (administered(RepoCourse.name.in_(self.stars | self.weights.keys()))
            if has_role('admin') else {})
        if is_professor:
            items.update(self.prepared())
        for student in StudentSections.of_user(self.user_id):
            name = student.shown.course_name
            items[name] = CourseItem(name, 'takes', [student.shown])
        if is_professor:
            items.update(self.taught(items))
        return items

    def others_named(self, words: list) -> list:
        """ Return the items of the courses that are not in items and that an administrator may
        enter too, whose names have some of the given words (fold()), by name, at most MAX_COURSES.
        None for other users """
        if not has_role('admin'):
            return []
        others = administered(db.or_(*(text_match(RepoCourse.name)(word) for word in words)))
        return [others[name] for name in sorted(others.keys() - self.items.keys())][:MAX_COURSES]

    def prepared(self) -> dict:
        """ Return the items of the courses of the repos of the user """
        items = {}
        for repo_course in RepoCourse.prepared_by(self.user_id):
            # The last one that a pull found goes first, and it is the one that the page shows
            items.setdefault(repo_course.name,
                CourseItem(repo_course.name, 'prepares', [], repo_course))
        return items

    def taught(self, others: dict) -> dict:
        """ Return the items of the courses that the user teaches, with their current sections. A
        course that they only taught before has its last section, but one that they also prepare is
        only a prepared one """
        courses = collections.defaultdict(list)
        for section in CourseSection.taught_by(self.user_id):
            courses[section.course_name].append(section)
        items = {}
        for name, sections in courses.items():
            current = [section for section in sections if not section.has_ended()]
            if current or name not in others or others[name].role == 'administers':
                items[name] = CourseItem(name, 'teaches', current or [current_section(sections)])
        return items

    def starred(self) -> set:
        """ Return the names of the courses with a star that the user may enter """
        return self.stars & self.items.keys()

    def ordered(self) -> list:
        """ Return the items in the order of the menu: the ones with a star, and then the most
        visited ones, where a course with a current section counts as one more visit, so a new one
        goes before the ones of other years """
        def order(item: CourseItem) -> tuple:
            return (item.name not in self.stars,
                -self.weights.get(item.name, 0) - int(item.is_current()), item.name)
        return sorted(self.items.values(), key=order)

    def rows(self) -> list:
        """ Return what the menu shows of its first courses. The ones that cannot be loaded are
        left out """
        rows = []
        for item in self.ordered()[:MAX_COURSES]:
            course = item.load()
            if course:
                rows.append({ 'course': course, 'name': item.name, 'role': item.role,
                    'places': item.places(), 'starred': item.name in self.stars })
        return rows

def administered(condition) -> dict:
    """ Return the items of the courses of any repo that satisfy the SQL condition, for an
    administrator, as {name: CourseItem} """
    # The last one that a pull found is the one that the page shows (CourseViewer)
    return { repo_course.name: CourseItem(repo_course.name, 'administers', [], repo_course)
        for repo_course in db.session.scalars(db.select(RepoCourse)
            .where(condition, RepoCourse.hidden.is_(False)).order_by(RepoCourse.id)) }
