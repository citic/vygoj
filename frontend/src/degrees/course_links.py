""" The requisites and corequisites that join the courses of a study plan, which its curriculum
shows as arrows (static/js/admin/requisite-arrows.js), and the ones to review: the plan asks for a
course that it does not have, or that it has too late. They are only warnings, since the official
plans have such cases. See "Requisites" in design/readme.adoc """
import dataclasses

from flask_babel import gettext

from degrees.plan_course import PlanCourse
from degrees.requisites import all_codes, parse_requisites

@dataclasses.dataclass
class CourseLinks:
    """ The courses of the plan that a course asks for, by their ids, and what is wrong in them """
    requisites: list
    corequisites: list
    # The ones that the plan has too late, in any of both lists
    late: list
    # Texts of the warnings, in the language of the user
    warnings: list

class LinkFinder:
    """ Finds the links between the courses that a curriculum shows (degrees/curriculum.py): the
    ones of an emphasis of a plan, or the ones that are common to all of them """

    def __init__(self, curriculum):
        self.emphasis = curriculum.emphasis
        self.items = curriculum.items
        # The courses by their codes in lower case. A slot that is several times in the plan is the
        # first one of them
        self.courses = {}
        for item in [*(item for term in curriculum.terms for item in term.courses),
                *curriculum.electives]:
            self.courses.setdefault(item.code.lower(), item)
        # The codes of every emphasis
        self.plan_codes = { item.code.lower() for item in curriculum.plan_items }

    def all_links(self) -> dict:
        """ Return the CourseLinks of each course, by its id """
        return { item.id: self.links_of(item) for item in self.items }

    def links_of(self, item: PlanCourse) -> CourseLinks:
        """ Return the links of a course. A requisite is taken before it, and a corequisite with it
        at the latest. An elective has no term, so it only needs that the plan has them """
        requisites, corequisites = (parse_requisites(text)
            for text in (item.requisites, item.corequisites))
        links = CourseLinks(self.ids_of(requisites), self.ids_of(corequisites), [], [])
        for code in self.codes_to_review(requisites, item.term and item.term - 1):
            self.warn(links, code, gettext('%(code)s is not in an earlier term', code=code))
        for code in self.codes_to_review(corequisites, item.term):
            self.warn(links, code, gettext('%(code)s is in a later term', code=code))
        return links

    def codes_to_review(self, requisites: list, last_term: int | None) -> list:
        """ Return the codes of the requisites that the curriculum does not have until the given
        term, or at all with None. One of the alternatives of a requisite is enough """
        def is_on_time(code: str) -> bool:
            course = self.courses.get(code.lower())
            return course is not None and (last_term is None
                or course.term is not None and course.term <= last_term)
        return list(dict.fromkeys(code for alternatives in requisites
            if not any(all(map(is_on_time, codes)) for codes in alternatives)
            for code in all_codes([alternatives]) if not is_on_time(code)))

    def warn(self, links: CourseLinks, code: str, late_text: str):
        """ Add to the links the warning of a code to review, with the text of a course that is too
        late, or with the reason why the curriculum does not have it in any term """
        course = self.courses.get(code.lower())
        if course is not None:
            links.late.append(course.id)
        if course is not None and course.term is None:
            late_text = gettext('%(code)s is an elective', code=code)
        elif course is None and code.lower() not in self.plan_codes:
            late_text = gettext('%(code)s is not in the plan', code=code)
        elif course is None:
            late_text = gettext('%(code)s is not in this emphasis', code=code) if self.emphasis \
                else gettext('%(code)s is only in some emphases', code=code)
        links.warnings.append(late_text)

    def ids_of(self, requisites: list) -> list:
        """ Return the ids of the courses that the requisites name, each one once """
        return list(dict.fromkeys(self.courses[code.lower()].id
            for code in all_codes(requisites) if code.lower() in self.courses))
