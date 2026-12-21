""" The grade of a student in a section (#228): the grades of its grading components weighed by
their weights, which the grading scheme of the section chooses (courses/grading_scheme.py): the
progress in the activities of the course (its graded problems and pages,
courses/material_points.py) and the grade of the concepts of its concept map
(courses/concept_assessment.py). A component that the course does not have weighs nothing, so a
course without concepts that weigh is graded by its activities alone. See "Assessment of concepts"
in design/readme.adoc """

from courses.concept_assessment import grade_view

# Grading components and their weights, as integer percentages that sum 100, in the order of the
# pages: the defaults of the grading scheme of a new section
COMPONENT_WEIGHTS = (('activities', 40), ('concepts', 60))

def component_weights(components: dict, weights: tuple = COMPONENT_WEIGHTS) -> dict:
    """ Return the weight of each component that the grade counts, the ones of the given grades
    ({kind: percentage, or None if the course does not have it}) whose weight is more than 0, as
    percentages of their sum, e.g. {'activities': 100.0} for a course without concepts """
    counted = { kind: weight for kind, weight in weights
        if components.get(kind) is not None and weight > 0 }
    total = sum(counted.values())
    return { kind: 100 * weight / total for kind, weight in counted.items() }

def section_grade(components: dict, weights: tuple = COMPONENT_WEIGHTS) -> float:
    """ Return the grade of a student in a section, a percentage: the given grades of its
    components ({kind: percentage, or None if the course does not have it}) weighed by
    component_weights(), or 0 if the course has none of them """
    return sum(components[kind] * weight / 100
        for kind, weight in component_weights(components, weights).items())

def grade_summary(components: dict, attempted: dict, weights: tuple = COMPONENT_WEIGHTS) -> dict:
    """ Return the grade of a student in a section for the pages, from the grades of its components
    and whether the student attempted something of each one ({kind: bool}): its value, its text
    rounded half up, and its level, a gray 0 while the student has attempted nothing that counts;
    the grade of each component that counts, and its weight, as text without needless decimals """
    counted = component_weights(components, weights)
    grade = section_grade(components, weights)
    return { 'value': grade,
        **grade_view(grade, 0, any(attempted[kind] for kind in counted)),
        'components': { kind: grade_view(components[kind], 0, attempted[kind])
            for kind in counted },
        'weights': { kind: f'{round(weight, 1):g}' for kind, weight in counted.items() } }
