""" The concept map of a course where it is taught (outlines/course_place.py). The one of the
outline in force takes the place of the one of the repo of its professor, which only counts while
the course has no outline with contents. Both are linked with the maps of the courses that the study
plan requires before it or with it, whose concepts it cites, relates to, and reassesses. See
"Concepts of the outlines" in design/readme.adoc """
import collections
import datetime

import vyg
from courses.concept_map import ConceptMap, CourseName, load_concept_map
from db import db
from degrees.degree import Degree, StudyPlan
from degrees.plan_course import InstitutionCourse, PlanCourse, bare_code
from degrees.requisites import all_codes, parse_requisites
from outlines.course_outline import CourseOutline
from outlines.course_place import CoursePlace

# Most courses that a course requires, directly or through others, whose concept maps are linked
# with its own, so a plan does not take the time or the memory of a worker
MAX_REQUISITES = 32

def plan_items_of(course_ids: list, date: datetime.date) -> dict:
    """ Return the places of the courses in the study plans (PlanCourse), {course id: PlanCourse[]},
    the one that rules each course on the date first: the plans that are in force, the ones of
    careers, and the last ones that started """
    found = { course_id: [] for course_id in course_ids }
    for item in db.session.scalars(db.select(PlanCourse).join(StudyPlan).join(Degree)
            .where(PlanCourse.course_id.in_(course_ids))
            .options(db.contains_eager(PlanCourse.plan).contains_eager(StudyPlan.degree))):
        found[item.course_id].append(item)
    def order(item: PlanCourse) -> tuple:
        start = item.plan.start_date()
        return (start is not None and start <= date, item.plan.is_career,
            start.toordinal() if start else 0, -item.id)
    return { course_id: sorted(items, key=order, reverse=True)
        for course_id, items in found.items() }

def required_courses(course_id: int, date: datetime.date) -> list:
    """ Return the courses of the institution (InstitutionCourse) that the given one requires, as
    requisites or corequisites, in the study plan that rules it on the date: directly or through
    others, the nearest ones first, once each, up to MAX_REQUISITES, and never itself, since two
    courses may require each other """
    item = next(iter(plan_items_of([course_id], date)[course_id]), None)
    if item is None:
        return []
    courses, needs = {}, collections.defaultdict(list)
    for other in db.session.scalars(db.select(PlanCourse).where(
            PlanCourse.plan_id == item.plan_id, PlanCourse.course_id.is_not(None))
            .options(db.joinedload(PlanCourse.course)).order_by(PlanCourse.id)):
        code = bare_code(other.code)
        courses[code] = other.course
        # A course may be several times in the plan, in other emphases
        needs[code] += [bare_code(needed) for text in (other.requisites, other.corequisites)
            for needed in all_codes(parse_requisites(text))]
    first = bare_code(item.code)
    # A dictionary keeps the order of its keys
    found, pending = { first: None }, collections.deque([first])
    while pending and len(found) <= MAX_REQUISITES:
        for code in needs[pending.popleft()]:
            # Plans name courses that they do not have, e.g. of a previous plan
            if code in courses and code not in found and len(found) <= MAX_REQUISITES:
                found[code] = None
                pending.append(code)
    return [courses[code] for code in list(found)[1:]]

def outline_map(outline: CourseOutline | None, course: InstitutionCourse) -> ConceptMap | None:
    """ Return the concept map of the outline of the course, not linked yet, or None if there is
    no outline or it has no contents """
    content = outline.content if outline else {}
    if not content.get('concept_map'):
        return None
    concept_map = load_concept_map(content['concept_map'], content['locales'],
        content.get('reassess_weight', 1))
    concept_map.course = CourseName(course.section_name(), course.name)
    return concept_map

def required_maps(course_id: int, date: datetime.date, repo_courses: dict) -> list:
    """ Return the concept maps of the courses that the one of the given id requires on the date
    (required_courses()): the ones of their outlines, or else the ones of the courses of the same
    name in the repo, {name: vyg.Course}, if it has them """
    required = required_courses(course_id, date)
    outlines = CourseOutline.in_force([course.id for course in required], date)
    maps = []
    for course in required:
        repo_course = repo_courses.get(course.section_name())
        concept_map = outline_map(outlines.get(course.id), course)
        if concept_map is None and repo_course:
            concept_map = repo_course.concept_map
        if concept_map is not None:
            maps.append(concept_map)
    return maps

def linked_outline_map(outline: CourseOutline, date: datetime.date) -> ConceptMap:
    """ Return the concept map of an outline for its page, linked with the ones of the outlines in
    force on the date, empty if it has no contents """
    concept_map = outline_map(outline, outline.course) or ConceptMap(outline.content['locales'])
    concept_map.link(required_maps(outline.course_id, date, {}))
    return concept_map

def link_course(course: vyg.Course, place: CoursePlace, repo_courses: dict):
    """ Give the course of a repo, just read, the concept map that it has in the place, linked with
    the ones of the courses that it requires, which may be in the same repo ({name: vyg.Course}).
    The course gets the warnings of its own map for its professor, or a single one if it has a map
    that the outline replaces. The mistakes of the outline are for who manages its unit """
    own_map, maps = course.concept_map, []
    if place.course_id is not None:
        outline = CourseOutline.in_force([place.course_id], place.date).get(place.course_id)
        official_map = outline_map(outline, outline.course) if outline else None
        if official_map is not None:
            if own_map.topics or own_map.warnings:
                course.add_warning('replaced_concept_map', { 'start': outline.start_name() })
            # Its key in the catalog is the one that the problems of the repo name
            official_map.course = own_map.course
            course.concept_map = official_map
        maps = required_maps(place.course_id, place.date, repo_courses)
    course.concept_map.link(maps)
    if course.concept_map is own_map:
        for code, params in own_map.warnings:
            course.add_warning(code, params)
