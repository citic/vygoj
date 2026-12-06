""" Points of the problems of a course, which the course page shows and weighs the grades with: the
sum of the points of the test cases of each problem (ProblemLoader.points()). They are found
without loading the problems, with the files of the version of the course read at once for all
of them (ProblemLoader.points_tree()), once for each version of a course in each worker, and kept
while the cache of courses keeps that version (see "Grades and progress" in design/readme.adoc) """
import logging
import threading
import weakref

import vyg
from problems.problem_loader import ProblemLoader
from repos.git_repo import GitError
from repos.git_tree import GitTree

logger = logging.getLogger(__name__)

# Points of the problems of each loaded course, as {course: {problem name: points}}. A course that
# the cache of courses drops loses its points too
_course_points = weakref.WeakKeyDictionary()
# The threads of a gunicorn worker share the points of the courses
_points_lock = threading.Lock()

def course_points(course: vyg.Course, problems: list) -> dict:
    """ Return the points of the given problems of the course, as {name: points} """
    with _points_lock:
        known = _course_points.get(course, {})
    missing = [problem for problem in problems if problem.name not in known]
    if missing:
        # Found without the lock, so a slow repo does not stop the other courses. Two threads may
        # find the same points, which are equal
        found = find_points(course, missing)
        with _points_lock:
            known = { **_course_points.get(course, {}), **found }
            _course_points[course] = known
    return { problem.name: known[problem.name] for problem in problems }

def find_points(course: vyg.Course, problems: list) -> dict:
    """ Return the points of the given problems of the course, as {name: points}, counted with
    the files of the version of the course read at once for all of them. If they cannot be read
    at once, each problem reads its own """
    try:
        tree = ProblemLoader.points_tree(course, problems)
    except (GitError, ValueError):
        logger.exception('course %s: could not list the folders of its problems', course.name)
        tree = None
    return { problem.name: problem_points(problem, tree) for problem in problems }

def problem_points(problem: vyg.Problem, tree: GitTree = None) -> int | float:
    """ Return the points of a problem of a course (normal_points()), counted with the given
    files of the version of its course, or else with new ones, or 0 with a warning in the log if
    its folder cannot be read """
    try:
        return normal_points(ProblemLoader.points(problem, tree))
    except (GitError, ValueError):
        logger.exception('problem %s: could not count its points', problem.name)
        return 0

def normal_points(points: int | float) -> int | float:
    """ Return the points with two decimals at most, as an integer if they are one (3, not
    3.0), as the course page shows them """
    points = round(points, 2)
    return int(points) if float(points).is_integer() else points

def total_points(points: dict) -> int | float:
    """ Return the sum of the points ({name: points}) of the problems that weigh something """
    return normal_points(sum(value for value in points.values() if value > 0))

def earned_points(grades: dict, points: dict) -> int | float:
    """ Return the points that the given grades ({name: percentage}) earned in the problems of the
    given points ({name: points}) that weigh something (normal_points()) """
    return normal_points(sum(grades.get(name, 0) * value / 100
        for name, value in points.items() if value > 0))

def weighted_progress(grades: dict, points: dict) -> float | None:
    """ Return the progress in the problems of the given points ({name: points}) with the given
    grades ({name: percentage}): the percentage of their points that the grades earned, or None if
    their points do not sum more than 0. Problems whose points are not more than 0 weigh nothing,
    and problems without a grade count as 0. course.js computes the same for the course page """
    weights = { name: value for name, value in points.items() if value > 0 }
    total = sum(weights.values())
    if not total:
        return None
    return sum(grades.get(name, 0) * value for name, value in weights.items()) / total
