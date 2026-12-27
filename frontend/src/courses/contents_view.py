""" The data of the table of the contents of a course (templates/contents_macros.html,
static/js/course/contents-table.js), which its page shows to the students, the professor, and the
administrators (courses/course_controller.py), and the page of a student to the professor of their
section, as the student sees it (courses/section_student.py) """
import flask
from flask_babel import get_locale

from courses.course_section import CourseSection
from courses.material_concepts import contents_concepts
from courses.material_dates import CourseDates
from courses.material_points import (concepts_of, drafts_of, earned_points,
    language_conflicts_of, media_of, points_of, total_points, weights_of)
from data_table import MAX_QUERY_LENGTH

def contents_view(dates: CourseDates, section: CourseSection | None, grades: dict,
        hide_drafts: bool, checked: bool = False) -> dict:
    """ Return what the table takes from the it of its page: the version of the course of the dates,
    the section that shows it, or None, the grades of the user in its materials ({name: grade}), and
    whether the drafts are left out, as the students see it. If checked, the concepts that the map
    of the course lacks are marked, and so are the problems whose languages are not the ones of the
    course, for its professor """
    course = dates.course
    values = dates.values
    points, drafts = points_of(values), drafts_of(values)
    return {
        'course': course,
        'section': section,
        # The dates of the materials for the Deadline column, which the contents leave out if
        # no material has them
        'dates': dates,
        # The names of the problems that are drafts, and whether the contents leave them out,
        # for a student, or mark them, for the professor and administrators
        'drafts': drafts,
        'hide_drafts': hide_drafts,
        # The drafts whose mark tells that their languages are not the ones of the course
        'language_conflicts': language_conflicts_of(values) if checked else frozenset(),
        # The search of the contents that the URL asks for (?q=), e.g. concept:loop from the
        # links of the concepts, which contents-table.js applies
        'query': flask.request.args.get('q', '')[:MAX_QUERY_LENGTH].strip(),
        # The concepts of the problems and pages that the table shows, for the Concepts column,
        # which the contents leave out if none has some
        'material_concepts': contents_concepts(course,
            concepts_of(values, drafts if hide_drafts else frozenset()), str(get_locale()),
            checked=checked),
        # The pages with a video or audio ({name: media}), whose icon tells it
        'media': media_of(values),
        'progress': grades,
        # The points of each problem and page, and what it weighs in the progress. The table
        # shows the weights only in a course that gives some, not when they are the points
        'points': points,
        'weights': weights_of(values),
        'show_weights': any(value.weight != value.points for value in values.values()
            if value.points > 0),
        # The points of the course, the ones of its materials that have some, and the ones that
        # the grades earned
        'total_points': total_points(points),
        'earned_points': earned_points(grades, points),
    }
