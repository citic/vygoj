""" The prerequisites of a concept that a student should review when they do not achieve it (#227),
so the interview of a dynamic assessment goes back to the one that fails: the concepts that it
depends on (depends_on, ConceptMap.prerequisites() of courses/concept_map.py), by the assessments
of the student in the section. The table of the concepts of the student shows them below the name
of the concept (StudentConcepts.suggestion() of courses/student_concepts.py). See "Assessment of
concepts" in design/readme.adoc """
import collections

from courses.concept_map import ConceptMap
from courses.material_points import grade_level

# Most prerequisites that are suggested for a concept, few enough to choose the next question
MAX_SUGGESTED = 5
# States of a concept of a student for the suggestions: the values recorded are in the lowest level
# of the grades (GRADE_LEVELS), or in another one; it has no values; and its course does not assess
# it, since another one that it requires defines it (ConceptMap.known)
FAILED = 'failed'
ACHIEVED = 'achieved'
UNASSESSED = 'unassessed'
OUTSIDE = 'outside'
# The states that are suggested, in their order
SUGGESTED_STATES = (FAILED, UNASSESSED, OUTSIDE)

def concept_state(code: str, concept_map: ConceptMap, records: dict, rubric) -> str:
    """ Return the state of the concept of the given code for a student with the given records
    ({concept code: ConceptRecord}), assessed with the rubric (Rubric). Only the criteria with
    values count, so a concept does not fail in the middle of its interview """
    if code not in concept_map.concepts:
        return OUTSIDE
    record = records.get(code)
    achievement = record.recorded_achievement(rubric) if record else None
    if achievement is None:
        return UNASSESSED
    return FAILED if grade_level(achievement) == 'failed' else ACHIEVED

def prerequisites_to_review(code: str, concept_map: ConceptMap, records: dict,
        rubric) -> list | None:
    """ Return the prerequisites that a student with the given records should review before the
    concept of the given code, as (code, state), up to MAX_SUGGESTED, in the order of
    SUGGESTED_STATES and the nearest ones first: the concepts that it depends on, and the ones of
    each of them that fails too, but not what is behind the others, whose cause is not known or
    not needed. Return an empty list if the student achieved all of them, so the difficulty is in
    the concept itself, or None if the concept does not fail or depends on nothing """
    prerequisites = concept_map.prerequisites(code)
    if not prerequisites or concept_state(code, concept_map, records, rubric) != FAILED:
        return None
    found = { state: [] for state in SUGGESTED_STATES }
    # Relations may make cycles, with a warning for the professor
    seen, pending = { code }, collections.deque(prerequisites)
    # Only the concepts that fail add others, so the walk is short in maps of any size
    while pending and len(found[FAILED]) < MAX_SUGGESTED:
        current = pending.popleft()
        if current in seen:
            continue
        seen.add(current)
        state = concept_state(current, concept_map, records, rubric)
        if state in found:
            found[state].append(current)
        if state == FAILED:
            pending.extend(concept_map.prerequisites(current))
    return [(other, state) for state, codes in found.items() for other in codes][:MAX_SUGGESTED]
