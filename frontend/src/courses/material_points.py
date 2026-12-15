""" Points of the materials of a course, problems and pages, which the course page shows and
weighs the grades with: the sum of the points of the test cases of each problem
(ProblemLoader.points()), and of the banks of questions of each page. Problems are counted
without loading them, with the files of the version of the course read at once for all of them
(ProblemLoader.points_tree()); pages are loaded (PageLoader.load()). They are found once for
each version of a course in each worker, and kept while the cache of courses keeps that version
(see "Grades and progress" in design/readme.adoc) """
import logging
import threading
import weakref

import vyg
from pages.page_loader import PageLoader
from problems.problem_loader import ProblemLoader
from repos.git_repo import GitError
from repos.git_tree import GitTree

logger = logging.getLogger(__name__)

# Points of the materials of each loaded course, as {course: {material name: points}}. A course
# that the cache of courses drops loses its points too
_course_points = weakref.WeakKeyDictionary()
# The threads of a gunicorn worker share the points of the courses
_points_lock = threading.Lock()

# Levels of the grades and progress of students, from the highest, with the lowest grade of each
# one (a percentage): complete from 100, passed from 67.5, borderline from 57.5 (e.g. a makeup
# exam), and failed below it. A grade from 99.5 to less than 100 shows 100 rounded, but it is
# passed, so the professor sees that it was not complete. GRADE_LEVELS of static/js/progress.js
# is the same
GRADE_LEVELS = { 'complete': 100, 'passed': 67.5, 'borderline': 57.5, 'failed': 0 }
# Level of a progress where the student attempted nothing, a 0 that is not a failure (gray), as
# UNATTEMPTED of static/js/progress.js
UNATTEMPTED = 'unattempted'

def course_points(course: vyg.Course, materials: list) -> dict:
    """ Return the points of the given problems and pages of the course, as {name: points} """
    with _points_lock:
        known = _course_points.get(course, {})
    missing = [material for material in materials if material.name not in known]
    if missing:
        # Found without the lock, so a slow repo does not stop the other courses. Two threads may
        # find the same points, which are equal
        found = find_points(course, missing)
        with _points_lock:
            known = { **_course_points.get(course, {}), **found }
            _course_points[course] = known
    return { material.name: known[material.name] for material in materials }

def find_points(course: vyg.Course, materials: list) -> dict:
    """ Return the points of the given problems and pages of the course, as {name: points}. The
    problems are counted with the files of the version of the course read at once for all of
    them; if they cannot be read at once, each problem reads its own """
    problems = [material for material in materials if isinstance(material, vyg.Problem)]
    tree = None
    if problems:
        try:
            tree = ProblemLoader.points_tree(course, problems)
        except (GitError, ValueError):
            logger.exception('course %s: could not list the folders of its problems', course.name)
    return { material.name: problem_points(material, tree) if isinstance(material, vyg.Problem)
        else page_points(material) for material in materials }

def problem_points(problem: vyg.Problem, tree: GitTree = None) -> int | float:
    """ Return the points of a problem of a course (normal_points()), counted with the given
    files of the version of its course, or else with new ones, or 0 with a warning in the log if
    its folder cannot be read """
    try:
        return normal_points(ProblemLoader.points(problem, tree))
    except (GitError, ValueError):
        logger.exception('problem %s: could not count its points', problem.name)
        return 0

def page_points(page: vyg.Page) -> int | float:
    """ Return the points of a page of a course, the ones of its banks of questions
    (normal_points()), or 0 with a warning in the log if its file cannot be read. Its file is
    converted, unless a worker loaded it before """
    try:
        return normal_points(PageLoader.load(page).calculate_total_points())
    except GitError:
        logger.exception('page %s: could not count its points', page.name)
        return 0

def normal_points(points: int | float) -> int | float:
    """ Return the points with two decimals at most, as an integer if they are one (3, not
    3.0), as the course page shows them """
    points = round(points, 2)
    return int(points) if float(points).is_integer() else points

def total_points(points: dict) -> int | float:
    """ Return the sum of the points ({name: points}) of the materials that weigh something """
    return normal_points(sum(value for value in points.values() if value > 0))

def earned_points(grades: dict, points: dict) -> int | float:
    """ Return the points that the given grades ({name: percentage}) earned in the materials of
    the given points ({name: points}) that weigh something (normal_points()) """
    return normal_points(sum(grades.get(name, 0) * value / 100
        for name, value in points.items() if value > 0))

def grade_level(grade: float, attempted: bool = True) -> str:
    """ Return the level of a grade or a progress (a percentage), whose color the pages show it in
    (data-grade-level of site.css): the first of GRADE_LEVELS whose lowest grade it reaches, or
    UNATTEMPTED if the student attempted none of its materials (some_attempted()) """
    if not attempted:
        return UNATTEMPTED
    return next((level for level, lowest in GRADE_LEVELS.items() if grade >= lowest), 'failed')

def some_attempted(grades: dict, points: dict) -> bool:
    """ Return whether the given grades ({name: percentage}) have one of a material of the given
    points ({name: points}) that weighs something: every run of a problem with points and every
    answer of a page with questions stores a grade, also 0, so the student attempted it """
    return any(name in grades for name, value in points.items() if value > 0)

def weighted_progress(grades: dict, points: dict) -> float | None:
    """ Return the progress in the materials of the given points ({name: points}) with the given
    grades ({name: percentage}): the percentage of their points that the grades earned, or None if
    their points do not sum more than 0. Materials whose points are not more than 0 weigh nothing,
    and materials without a grade count as 0. course.js computes the same for the course page """
    weights = { name: value for name, value in points.items() if value > 0 }
    total = sum(weights.values())
    if not total:
        return None
    return sum(grades.get(name, 0) * value for name, value in weights.items()) / total
