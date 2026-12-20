""" The grade of a student in a section (#228): the grades of its parts weighed by their weights,
the progress in the activities of the course (its graded problems and pages,
courses/material_points.py) and the grade of the concepts of its concept map
(courses/concept_assessment.py). A part that the course does not have weighs nothing, so a course
without concepts that weigh is graded by its activities alone. See "Assessment of concepts" in
design/readme.adoc """

# Parts of the grade and their weights, as percentages, in the order of the pages. These are the
# defaults; the settings of a section will choose them (#228)
PART_WEIGHTS = (('activities', 40), ('concepts', 60))

def part_weights(parts: dict, weights: tuple = PART_WEIGHTS) -> dict:
    """ Return the weight of each part that the grade counts, the ones of the given grades
    ({part: percentage, or None if the course does not have it}) whose weight is more than 0, as
    percentages of their sum, e.g. {'activities': 100.0} for a course without concepts """
    counted = { part: weight for part, weight in weights
        if parts.get(part) is not None and weight > 0 }
    total = sum(counted.values())
    return { part: 100 * weight / total for part, weight in counted.items() }

def section_grade(parts: dict, weights: tuple = PART_WEIGHTS) -> float:
    """ Return the grade of a student in a section, a percentage: the given grades of its parts
    ({part: percentage, or None if the course does not have it}) weighed by part_weights(), or 0
    if the course has none of them """
    return sum(parts[part] * weight / 100
        for part, weight in part_weights(parts, weights).items())
