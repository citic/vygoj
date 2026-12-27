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

def course_links(terms: list) -> dict:
    """ Return the CourseLinks of each course of the terms (PlanTerm), by its id. A slot that is
    several times in the plan is the first one of them """
    courses = {}
    for term in terms:
        for item in term.courses:
            courses.setdefault(item.code.lower(), item)
    return { item.id: links_of(item, courses) for term in terms for item in term.courses }

def links_of(item: PlanCourse, courses: dict) -> CourseLinks:
    """ Return the links of the course of the plan with the ones of the given dictionary, by their
    codes in lower case """
    requisites, corequisites = (parse_requisites(text)
        for text in (item.requisites, item.corequisites))
    links = CourseLinks(ids_of(requisites, courses), ids_of(corequisites, courses), [], [])
    # A requisite is taken before the course, and a corequisite with it at the latest
    for code, course in courses_to_review(requisites, courses, item.term - 1):
        links.warnings.append(missing_text(code) if course is None
            else gettext('%(code)s is not in an earlier term', code=course.code))
        links.late.extend([course.id] if course else [])
    for code, course in courses_to_review(corequisites, courses, item.term):
        links.warnings.append(missing_text(code) if course is None
            else gettext('%(code)s is in a later term', code=course.code))
        links.late.extend([course.id] if course else [])
    return links

def missing_text(code: str) -> str:
    """ Return the warning of a course that the plan does not have """
    return gettext('%(code)s is not in the plan', code=code)

def courses_to_review(requisites: list, courses: dict, last_term: int) -> list:
    """ Return the requisites that the plan does not have until the given term, as [(code, course)],
    with None as the course if the plan does not have it at all. One of the alternatives of a
    requisite is enough """
    def is_on_time(code: str) -> bool:
        course = courses.get(code.lower())
        return course is not None and course.term <= last_term
    codes = [code for alternatives in requisites
        if not any(all(map(is_on_time, codes)) for codes in alternatives)
        for code in all_codes([alternatives]) if not is_on_time(code)]
    return [(code, courses.get(code.lower())) for code in dict.fromkeys(codes)]

def ids_of(requisites: list, courses: dict) -> list:
    """ Return the ids of the courses of the plan that the requisites name, each one once """
    return list(dict.fromkeys(courses[code.lower()].id for code in all_codes(requisites)
        if code.lower() in courses))
