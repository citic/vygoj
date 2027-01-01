""" The content of the outline of a course, its official program (programa del curso): what a file
of the curriculum of a study plan (outlines/curriculum_file.py) has of a course besides its place in
the plan, e.g. in YAML:

    hours: {theory: 3, laboratory: 2}                # lessons per week
    description: {es: "...", en: "..."}              # paragraphs, in Markdown
    general_objective: {es: "..."}
    objectives:                                      # specific ones, by their code, in order
      reuse: {es: "Reutilizar código..."}
    references: ["Apellido, N. (año). *Título*. Editorial."]
    concept_map:                                     # its contents (courses/concept_map.py)
      input_output:
        name: {es: Entrada y salida}
        objectives: [reuse]                          # the ones that it contributes to
        concepts: {...}
    reassess_weight: 0.5                             # of the concepts of the courses it requires

The content that the database keeps is an object with these fields, the ones that the file has, and
the locales of their texts, the main one first, or none if they may be in any. The code, name,
credits, and requisites of the course are not in it: they are the ones of its study plan.

The file is written by hand and reviewed before it is stored, so a value that is not valid is an
error, which stops the load, and what an outline lacks is a warning (outline_warnings()). Only the
mistakes of the concept map are warnings too, as in the repos of the professors. See "Course
outlines" in design/readme.adoc """
from flask_babel import gettext, lazy_gettext

from content.material_warnings import warning_text
from courses.concept_map import ConceptMap, check_text, load_concept_map, localized
from problems.problem_config import MAX_WEIGHT, check_weight
from repos.student_repo import NAME_PATTERN

# Kinds of lessons of a course, as {value: name}, in the order of the outline
HOUR_KINDS = {
    'theory': lazy_gettext('theory'),
    'practice': lazy_gettext('practice'),
    'laboratory': lazy_gettext('laboratory'),
}
# Names of the fields of an outline, in its order
OUTLINE_FIELDS = {
    'hours': lazy_gettext('Class hours'),
    'description': lazy_gettext('Description'),
    'general_objective': lazy_gettext('General objective'),
    'objectives': lazy_gettext('Specific objectives'),
    'concept_map': lazy_gettext('Contents'),
    'references': lazy_gettext('References'),
    'reassess_weight': lazy_gettext('Weight of the reassessed concepts'),
}
# The ones that an outline does not need
OPTIONAL_FIELDS = ('reassess_weight',)
# Most hours per week of each kind, and the most objectives and references
MAX_HOURS = 60
MAX_OBJECTIVES = 50
MAX_REFERENCES = 100
# Most characters of the description, of an objective, and of a reference, in each language
MAX_DESCRIPTION_LENGTH = 10_000
MAX_OBJECTIVE_LENGTH = 2000
MAX_REFERENCE_LENGTH = 1000
# Most names that a warning lists
MAX_LISTED = 10

class ContentError(ValueError):
    """ A field of an outline that is not valid. Its message is for the user """

def read_content(data: dict, locales: list) -> tuple:
    """ Return the content of the outline of the object of a course, whose texts are in the given
    locales, {} if it has no field of an outline, and the texts of its errors """
    content, errors = {}, []
    for field, check in CHECKS.items():
        if data.get(field) is None:
            continue
        try:
            content[field] = check(data[field], locales)
        except ContentError as error:
            errors.append(f'{OUTLINE_FIELDS[field]}: {error}')
    return { 'locales': locales, **content } if content else {}, errors

def _check_language(text: str | dict, locales: list) -> str | dict:
    """ Return the text if its languages are in the locales, or raise ContentError """
    unknown = [language for language in text if language not in locales] \
        if isinstance(text, dict) and locales else []
    if unknown:
        raise ContentError(gettext('the language %(language)s is not one of the locales of the'
            ' file: %(locales)s', language=unknown[0], locales=', '.join(locales)))
    return text

def _check_text(value, locales: list, max_length: int) -> str | dict:
    """ Return the value if it is a text, or one per language, or raise ContentError """
    try:
        return _check_language(check_text(value, max_length), locales)
    except ContentError:
        raise
    except ValueError as error:
        raise ContentError(gettext('it must be a text of up to %(count)d characters, or one per'
            ' language, e.g. {es: Texto, en: Text}', count=max_length)) from error

def _check_hours(value, _locales: list) -> dict:
    """ Return the hours of each kind, {kind: number}, or raise ContentError """
    if (not isinstance(value, dict) or not value or not set(value) <= set(HOUR_KINDS)
            or not all(isinstance(hours, (int, float)) and not isinstance(hours, bool)
                and 0 <= hours <= MAX_HOURS for hours in value.values())):
        raise ContentError(gettext('they must be the hours per week of some of these kinds:'
            ' %(kinds)s, e.g. {theory: 3, laboratory: 2}', kinds=', '.join(HOUR_KINDS)))
    return value

def _check_objectives(value, locales: list) -> dict:
    """ Return the specific objectives by their codes, or raise ContentError """
    if (not isinstance(value, dict) or len(value) > MAX_OBJECTIVES
            or not all(NAME_PATTERN.fullmatch(code) for code in value)):
        raise ContentError(gettext('they must be an object of up to %(count)d objectives by their'
            ' codes, e.g. {reuse: {es: Reutilizar código, en: Reuse code}}', count=MAX_OBJECTIVES))
    return { code: _check_text(text, locales, MAX_OBJECTIVE_LENGTH)
        for code, text in value.items() }

def _check_references(value, locales: list) -> list:
    """ Return the list of references, or raise ContentError """
    if not isinstance(value, list) or len(value) > MAX_REFERENCES:
        raise ContentError(gettext('they must be a list of up to %(count)d texts',
            count=MAX_REFERENCES))
    return [_check_text(text, locales, MAX_REFERENCE_LENGTH) for text in value]

def _check_concept_map(value, _locales: list) -> dict:
    """ Return the object of the concept map, whose mistakes are warnings, or raise
    ContentError """
    if not isinstance(value, dict):
        raise ContentError(gettext('they must be the concept map of the course, an object of'
            ' topics by their codes'))
    return value

def _check_weight(value, _locales: list) -> int | float:
    """ Return the weight of the concepts of other courses that the course reassesses, unless they
    set theirs, or raise ContentError """
    try:
        return check_weight(value)
    except ValueError as error:
        raise ContentError(gettext('it must be a number from 0 to %(count)d',
            count=MAX_WEIGHT)) from error

# The functions that check each field, as check(value, locales)
CHECKS = {
    'hours': _check_hours,
    'description': lambda value, locales: _check_text(value, locales, MAX_DESCRIPTION_LENGTH),
    'general_objective': lambda value, locales: _check_text(value, locales, MAX_OBJECTIVE_LENGTH),
    'objectives': _check_objectives,
    'references': _check_references,
    'concept_map': _check_concept_map,
    'reassess_weight': _check_weight,
}

# Warnings -----------------------------------------------------------------------------------------

def outline_warnings(content: dict, language: str, concept_map: ConceptMap = None) -> list:
    """ Return the texts of what the outline of the content lacks: the fields that it does not
    have, the mistakes of its concept map, the topics that contribute to no objective, and the
    objectives without a topic that contributes to them (#262), with the names of the topics in the
    language. concept_map is its map linked with the ones of the courses that it requires, whose
    concepts it may name wrongly, or else its own one """
    concept_map = concept_map or load_concept_map(content.get('concept_map'), content['locales'])
    missing = [str(name) for field, name in OUTLINE_FIELDS.items()
        if field not in OPTIONAL_FIELDS and not content.get(field)]
    warnings = [gettext('The outline lacks: %(fields)s.', fields=', '.join(missing))] \
        if missing else []
    warnings += [warning_text(code, params) for code, params in concept_map.warnings]
    objectives = content.get('objectives')
    # Without any of both, the missing field tells it already
    if objectives and concept_map.topics:
        warnings += coverage_warnings(concept_map, objectives, language)
    return warnings

def coverage_warnings(concept_map: ConceptMap, objectives: dict, language: str) -> list:
    """ Return the texts of the topics of the map without an objective, of the objectives without a
    topic, and of the ones that topics name but the outline does not have """
    lacking, covered, unknown = [], set(), {}
    for topic, codes in topic_objectives(concept_map):
        unknown.update(dict.fromkeys(code for code in codes if code not in objectives))
        known = [code for code in codes if code in objectives]
        covered.update(known)
        # A topic that only contains others contributes with them
        if not known and (topic.concepts or topic.reassess or not topic.topics):
            lacking.append(concept_map.text(topic.name, language))
    warnings = []
    if lacking:
        warnings.append(gettext('Contents that contribute to no specific objective: %(topics)s.'
            ' Write the codes of their objectives, e.g. objectives: [%(code)s].',
            topics=listed(lacking), code=next(iter(objectives))))
    uncovered = [localized(text, language, concept_map.fallback)
        for code, text in objectives.items() if code not in covered]
    if uncovered:
        warnings.append(gettext('Specific objectives without contents that contribute to them:'
            ' %(objectives)s', objectives=listed(uncovered)))
    if unknown:
        warnings.append(gettext('Contents name objectives that the outline does not have:'
            ' %(codes)s', codes=listed(list(unknown))))
    return warnings

def topic_objectives(concept_map: ConceptMap) -> list:
    """ Return the topics of the map, in the order of the tree, with the codes of the objectives
    that each one contributes to, as [(topic, codes)]: its own ones, or else the ones of the
    topic that contains it """
    found = []
    def visit(topics: list, inherited: list):
        # Bounded by MAX_TOPIC_DEPTH of the map, so the recursion cannot run out of stack
        for topic in topics:
            codes = inherited if topic.objectives is None else topic.objectives
            found.append((topic, codes))
            visit(topic.topics, codes)
    visit(concept_map.topics, [])
    return found

def listed(names: list) -> str:
    """ Return the names for a warning, the first MAX_LISTED ones """
    return '; '.join(names[:MAX_LISTED]) + ('; ...' if len(names) > MAX_LISTED else '')
