""" Points and weights of the materials of a course, problems and pages, the exercises of the
grade. The course page shows the points: the sum of the points of the test cases of each problem
(ProblemLoader.summary()), and of the banks of questions of each page. The weights weigh
the grades in the progress of the units and of the course: the weight that the catalog of the
course or the configuration file of the problem gives, or else its points. Problems that are
drafts have no points and weigh nothing, for every user. Problems are counted
without loading them, with the files of the version of the course read at once for all of them
(ProblemLoader.points_tree()); pages are loaded (PageLoader.load()). The concepts that each
material cites (courses/material_concepts.py) and the media that each page plays, for its icon in
the contents of the course, are read in the same pass. They are found once for
each version of a course in each worker, and kept while the cache of courses keeps that version
(see "Grades and progress" in design/readme.adoc) """
import logging
import threading
import typing
import weakref

import vyg
from courses.course_contents import list_materials
from pages.page_loader import PageLoader
from problems.problem_loader import ProblemLoader
from repos.git_repo import GitError
from repos.git_tree import GitTree

logger = logging.getLogger(__name__)

class MaterialValue(typing.NamedTuple):
    """ What a problem or page is worth in its course, the concepts that it cites, and what it
    plays """
    # The points that students may earn in it
    points: int | float
    # What its grade weighs in the grade of the exercises, never negative
    weight: int | float
    # Whether it is a problem that students do not see: its authors have not finished it, or its
    # languages and the ones of the course have none in common (language_conflict)
    draft: bool = False
    # The codes of the concepts that it cites, once each, as its authors wrote them
    concepts: tuple = ()
    # What a page plays (page_media()): 'video', 'audio', or '' for the other ones and for problems
    media: str = ''
    # Whether it is a draft because of its languages (has_language_conflict() of
    # problems/problem_loader.py), which only the professor of the course is told
    language_conflict: bool = False

# Values of the materials of each loaded course, as {course: {material name: MaterialValue}}. A
# course that the cache of courses drops loses its values too
_course_values = weakref.WeakKeyDictionary()
# The threads of a gunicorn worker share the values of the courses
_values_lock = threading.Lock()

# Levels of the grades and progress of students, from the highest, with the lowest grade of each
# one (a percentage): complete from 100, passed from 67.5, borderline from 57.5 (e.g. a makeup
# exam), and failed below it. A grade from 99.5 to less than 100 shows 100 rounded, but it is
# passed, so the professor sees that it was not complete. GRADE_LEVELS of static/js/progress.js
# is the same
GRADE_LEVELS = { 'complete': 100, 'passed': 67.5, 'borderline': 57.5, 'failed': 0 }
# Level of a progress where the student attempted nothing, a 0 that is not a failure (gray), as
# UNATTEMPTED of static/js/progress.js
UNATTEMPTED = 'unattempted'

def course_values(course: vyg.Course, materials: list) -> dict:
    """ Return the values of the given problems and pages of the course, as {name:
    MaterialValue} """
    with _values_lock:
        known = _course_values.get(course, {})
    missing = [material for material in materials if material.name not in known]
    if missing:
        # Found without the lock, so a slow repo does not stop the other courses. Two threads may
        # find the same values, which are equal
        found = find_values(course, missing)
        with _values_lock:
            known = { **_course_values.get(course, {}), **found }
            _course_values[course] = known
    return { material.name: known[material.name] for material in materials }

def points_of(values: dict) -> dict:
    """ Return the points of the materials of the values ({name: MaterialValue}) as {name:
    points} """
    return { name: value.points for name, value in values.items() }

def weights_of(values: dict) -> dict:
    """ Return what the materials of the values ({name: MaterialValue}) weigh in the grade of the
    exercises, as {name: weight} """
    return { name: value.weight for name, value in values.items() }

def drafts_of(values: dict) -> set:
    """ Return the names of the problems of the values ({name: MaterialValue}) that are drafts, also
    the ones of language_conflicts_of(), which the students do not see either """
    return { name for name, value in values.items() if value.draft }

def language_conflicts_of(values: dict) -> set:
    """ Return the names of the problems of the values ({name: MaterialValue}) that are drafts
    because their languages and the ones of the course have none in common """
    return { name for name, value in values.items() if value.language_conflict }

def problem_values(course: vyg.Course) -> dict:
    """ Return the values of the problems of the course, as {name: MaterialValue}, in the order of
    the course page. Its pages are not loaded, which would convert them """
    return course_values(course, [material for _, material in list_materials(course.contents)
        if isinstance(material, vyg.Problem)])

def course_drafts(course: vyg.Course) -> set:
    """ Return the names of the problems of the course that are drafts """
    return drafts_of(problem_values(course))

def concepts_of(values: dict, hidden: set = frozenset()) -> dict:
    """ Return the codes of the concepts of the materials of the values ({name: MaterialValue}) as
    {name: codes}, without the ones of the hidden names (drafts) """
    return { name: value.concepts for name, value in values.items() if name not in hidden }

def media_of(values: dict) -> dict:
    """ Return what the pages of the values ({name: MaterialValue}) play, as {name: media}, only the
    ones that have a video or audio """
    return { name: value.media for name, value in values.items() if value.media }

def find_values(course: vyg.Course, materials: list) -> dict:
    """ Return the values of the given problems and pages of the course, as {name: MaterialValue}.
    The problems are counted with the files of the version of the course read at once for all of
    them; if they cannot be read at once, each problem reads its own """
    problems = [material for material in materials if isinstance(material, vyg.Problem)]
    tree = None
    if problems:
        try:
            tree = ProblemLoader.points_tree(course, problems)
        except (GitError, ValueError):
            logger.exception('course %s: could not list the folders of its problems', course.name)
    return { material.name: problem_value(material, tree) if isinstance(material, vyg.Problem)
        else page_value(material) for material in materials }

def material_value(points: int | float, weight: int | float | None,
        draft: bool = False, concepts: list = (),
        language_conflict: bool = False) -> MaterialValue:
    """ Return the value of a material with the given points (normal_points()), weight, and codes
    of concepts: without weight (None), it weighs its points, and without points, e.g. a problem
    without test cases or a page without questions, it has nothing to grade, so it weighs nothing.
    Neither does a draft, whose points do not count until its authors finish it, nor a problem
    without languages of the course, which is a draft too """
    concepts = tuple(concepts)
    if draft or language_conflict:
        return MaterialValue(0, 0, True, concepts, language_conflict=language_conflict)
    points = normal_points(points)
    if points <= 0:
        return MaterialValue(points, 0, concepts=concepts)
    return MaterialValue(points, points if weight is None else weight, concepts=concepts)

def problem_value(problem: vyg.Problem, tree: GitTree = None) -> MaterialValue:
    """ Return the value of a problem of a course, counted with the given files of the version of
    its course, or else with new ones, or one of 0 with a warning in the log if its folder cannot
    be read, a draft only if its entry in the catalog tells it """
    try:
        return material_value(*ProblemLoader.summary(problem, tree))
    except (GitError, ValueError):
        logger.exception('problem %s: could not count its points', problem.name)
        return MaterialValue(0, 0, problem.is_draft())

def page_value(page: vyg.Page) -> MaterialValue:
    """ Return the value of a page of a course, with the points of its banks of questions, or one
    of 0 with a warning in the log if its file cannot be read. Its file is
    converted, unless a worker loaded it before """
    try:
        loaded = PageLoader.load(page)
        return material_value(loaded.calculate_total_points(), page.weight,
            concepts=loaded.concepts)._replace(media=page_media(loaded))
    except GitError:
        logger.exception('page %s: could not count its points', page.name)
        return MaterialValue(0, 0)

def page_media(page: vyg.Page) -> str:
    """ Return what the loaded page plays: 'video' if its content has some, or else 'audio' if it
    has some, or else ''. The content is sanitized, so '<' only starts tags in it """
    return next((media for media in ('video', 'audio')
        if any(f'<{media}' in part for part in page.content_parts)), '')

def normal_points(points: int | float) -> int | float:
    """ Return the points with two decimals at most, as an integer if they are one (3, not
    3.0), as the course page shows them """
    points = round(points, 2)
    return int(points) if float(points).is_integer() else points

def total_points(points: dict) -> int | float:
    """ Return the sum of the points ({name: points}) of the materials that have some """
    return normal_points(sum(value for value in points.values() if value > 0))

def earned_points(grades: dict, points: dict) -> int | float:
    """ Return the points that the given grades ({name: percentage}) earned in the materials of
    the given points ({name: points}) that have some (normal_points()) """
    return normal_points(sum(grades.get(name, 0) * value / 100
        for name, value in points.items() if value > 0))

def grade_level(grade: float, attempted: bool = True) -> str:
    """ Return the level of a grade or a progress (a percentage), whose color the pages show it in
    (data-grade-level of site.css): the first of GRADE_LEVELS whose lowest grade it reaches, or
    UNATTEMPTED if the student attempted none of its materials (some_attempted()) """
    if not attempted:
        return UNATTEMPTED
    return next((level for level, lowest in GRADE_LEVELS.items() if grade >= lowest), 'failed')

def some_attempted(grades: dict, weights: dict) -> bool:
    """ Return whether the given grades ({name: percentage}) have one of a material of the given
    weights ({name: weight}) that weighs something: every run of a problem with points and every
    answer of a page with questions stores a grade, also 0, so the student attempted it """
    return any(name in grades for name, weight in weights.items() if weight > 0)

def weighted_progress(grades: dict, weights: dict) -> float | None:
    """ Return the progress in the materials of the given weights ({name: weight}) with the given
    grades ({name: percentage}): the average of the grades weighed by them, or None if nothing
    weighs. Materials without a grade count as 0. contents-table.js computes the same for the course
    page """
    total = sum(weights.values())
    if not total:
        return None
    return sum(grades.get(name, 0) * weight for name, weight in weights.items()) / total
