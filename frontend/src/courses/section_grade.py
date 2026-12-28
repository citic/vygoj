""" The grade of a student in a section (#228, #229): the grades of the components of its
assessment scheme weighed by their weights (courses/assessment_scheme.py): the progress in the
exercises of the course (its graded problems and pages, courses/material_points.py), the grade of
the concepts of its concept map (courses/concept_assessment.py), and the components of assessment
tasks that the professor adds, the average of the best tasks that count of the student
(courses/task_grade.py). A component that the course does not have weighs nothing, so a
course without concepts that weigh is graded by its other components alone. See "Assessment of
concepts" in design/readme.adoc """

import statistics

from courses.concept_assessment import grade_view

# Components of the catalog and their weights, as integer percentages that sum 100, in the order of
# the pages: the defaults of the assessment scheme of a new section of a course with concepts, and
# of one without them
COMPONENT_WEIGHTS = (('exercises', 40), ('concepts', 60))
EXERCISE_WEIGHTS = (('exercises', 100), ('concepts', 0))
# The ones of a section without a repo, which has neither of them: its professors add others
NO_WEIGHTS = (('exercises', 0), ('concepts', 0))

def default_weights(has_concepts: bool) -> tuple:
    """ Return the weights of the components of the scheme of a new section of a course with
    concepts that weigh, or without them """
    return COMPONENT_WEIGHTS if has_concepts else EXERCISE_WEIGHTS

def component_weights(components: dict, weights: tuple = COMPONENT_WEIGHTS) -> dict:
    """ Return the weight of each component that the grade counts, the ones of the given grades
    ({key: percentage, or None if the course does not have it}, by the keys of the weights,
    AssessmentComponent.key()) whose weight is more than 0, as percentages of their sum, e.g.
    {'exercises': 100.0} for a course without concepts """
    counted = { kind: weight for kind, weight in weights
        if components.get(kind) is not None and weight > 0 }
    total = sum(counted.values())
    return { kind: 100 * weight / total for kind, weight in counted.items() }

def section_grade(components: dict, weights: tuple = COMPONENT_WEIGHTS) -> float:
    """ Return the grade of a student in a section, a percentage: the given grades of its
    components ({key: percentage, or None if the course does not have it}) weighed by
    component_weights(), or 0 if the course has none of them """
    return sum(components[kind] * weight / 100
        for kind, weight in component_weights(components, weights).items())

def grade_summary(components: dict, attempted: dict, weights: tuple = COMPONENT_WEIGHTS,
        names: dict = None) -> dict:
    """ Return the grade of a student in a section for the pages, from the grades of its components
    and whether the student attempted something of each one ({key: bool}): its value, its text
    rounded half up, and its level, a gray 0 while the student has attempted nothing that counts;
    the grade of each component that counts, its weight, as text without needless decimals, and
    the names of the ones that the professor added ({key: name}; the pages name the ones of the
    catalog) """
    counted = component_weights(components, weights)
    grade = section_grade(components, weights)
    names = names or {}
    return { 'value': grade,
        **grade_view(grade, 0, any(attempted[key] for key in counted)),
        'components': { key: grade_view(components[key], 0, attempted[key]) for key in counted },
        'weights': { key: f'{round(weight, 1):g}' for key, weight in counted.items() },
        'names': { key: names[key] for key in counted if key in names } }

def average_summary(students: list, empty: dict, weights: tuple = COMPONENT_WEIGHTS,
        names: dict = None) -> dict:
    """ Return the average of the grades of the students of a section for the pages, as
    grade_summary(), from the grades of the components of each one and whether they attempted
    something of them ((components, attempted), as grade_summary() takes them), and the components
    of a student who attempted nothing. As in the tables of the page of the section, the students
    who attempted nothing do not count: neither in the average of the grades, nor in the one of
    each component """
    averages, attempted = {}, {}
    for key, nothing in empty.items():
        grades = [components[key] for components, some in students if some[key]]
        averages[key] = statistics.fmean(grades) if grades else nothing
        attempted[key] = bool(grades)
    counted = component_weights(empty, weights)
    totals = [section_grade(components, weights) for components, some in students
        if any(some[key] for key in counted)]
    average = statistics.fmean(totals) if totals else 0
    return { **grade_summary(averages, attempted, weights, names), 'value': average,
        **grade_view(average, 0, bool(totals)) }
