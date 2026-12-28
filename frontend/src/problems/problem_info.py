""" The information of a problem for the side panel of the problem page and of the course contents
(static/js/components/side-panel.js): its authors, concepts, creation date, recommended and average
times, and its test cases, with their points, difficulty, and description, which
templates/problem_info.html shows as an HTML fragment. These fields come from the configuration
file of the problem (problem_config.py), and the backend does not need them """
import datetime
import sys

import flask
from flask_babel import format_date, get_locale

import vyg
from activity_log import log_event
from courses.course_controller import CourseController
from courses.course_viewer import owns_version
from courses.material_concepts import material_concepts
from problems.problem_config import DIFFICULTIES, INFO_FIELDS, is_valid
from problems.problem_controller import fetch_problem_version

class ProblemInfoController:
    """ The information panel of the problems """

    @staticmethod
    def get_info(course_name: str, problem_name: str):
        """ Answer the information of the problem in the version of its course that the logged
        user sees, as an HTML fragment, or 404 as its page. Opening it is an info event of the
        activity log """
        problem, section_code = fetch_problem_version(course_name, problem_name)
        log_event('info', course=course_name, section_code=section_code, material=problem_name,
            type='problem')
        return flask.render_template('problem_info.html',
            it={ **problem_info(problem, checked=owns_version(problem.get_course())),
                # The version of the course that the links of the concepts keep
                'chosen': CourseController.chosen_version(course_name, section_code) })

def problem_info(problem: vyg.Problem, checked: bool) -> dict:
    """ Return the information of the problem for templates/problem_info.html: its title, its valid
    fields of INFO_FIELDS, the name of its course, its concepts with their names in the language of
    the user, as the concept map of its course names them, the search of the contents of the course
    by each one, and, for the professor of the course (checked), the marks and the warnings of the
    ones that the map lacks (material_concepts(), None without concepts), its creation date written
    in that language (empty if it has none), its test cases as rows, whether any of them has a
    description, and the difficulties that they have, so the table and its legend leave them out
    otherwise """
    # The catalog of the course may set the fields of its problems too, which problem_config.py
    # does not check
    fields = { field: value for field in INFO_FIELDS
        if (value := getattr(problem, field)) and is_valid(field, value) }
    rows = info_rows(problem)
    return {
        'title': problem.title or problem.statement_title or problem.name,
        'fields': fields,
        'course_name': problem.get_course().name,
        'concepts': (material_concepts(problem, str(get_locale()), checked)
            if 'concepts' in fields else None),
        'created': (format_date(datetime.date.fromisoformat(fields['creation_date']), 'long')
            if 'creation_date' in fields else ''),
        'tests': rows,
        'descriptions': any(row['description'] for row in rows),
        'difficulties': [difficulty for difficulty in DIFFICULTIES
            if any(row['difficulty'] == difficulty for row in rows)],
    }

def info_rows(problem: vyg.Problem) -> list:
    """ Return a row of the table of test cases of the information panel for each test case of the
    problem, numbered from 1 as the tabs of the problem page, and one more for the ones that each
    student must write, if any (number None). Each row has its points, and its share of the most
    points of a row, a percentage for the length of its bar (0 for points of 0 or less). Values
    that are not valid, e.g. of the catalog of the course, are left out """
    rows = [{ 'number': number, 'hidden': test.hidden is True,
        'points': number_or_zero(test.points),
        'difficulty': test.difficulty if test.difficulty in DIFFICULTIES else '',
        'description': test.description if isinstance(test.description, str) else '' }
        for number, test in enumerate(problem.tests, 1)]
    if problem.min_solution_tests:
        rows.append({ 'number': None, 'hidden': False, 'difficulty': '', 'description': '',
            'required': problem.min_solution_tests,
            'points': number_or_zero(problem.min_solution_tests * problem.solution_test_points) })
    most = max((row['points'] for row in rows), default=0)
    for row in rows:
        share = round(100 * row['points'] / most, 2) if most > 0 and row['points'] > 0 else 0
        row['share'] = int(share) if share == int(share) else share
    return rows

def number_or_zero(value) -> int | float:
    """ Return the value if it is a finite number, or 0 otherwise """
    # Comparing with the largest float rejects NaN, the infinities, and integers too large for a
    # float, as problem_config.py does
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    return value if is_number and abs(value) <= sys.float_info.max else 0
