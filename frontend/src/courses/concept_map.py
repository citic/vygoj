""" The concept map of a course: the concepts that its students learn, ordered in a tree of topics,
and the relations between them (#228). The entry of the course in the catalog sets it in
concept_map, an object of topics by their code, or an include of the file that has it
(courses/course_config.py), e.g. in YAML:

    subroutines:
      name: {es: Subrutinas, en: Subroutines}
      objectives: [reuse]                                    # of the outline of the course
      reassess:                                              # concepts of the courses it requires
        - subroutine_call
        - parameter: {weight: 0.5, depends_on: [overloading]}
      concepts:
        overloading: {es: Sobrecarga, en: Overloading}       # short form: its name
        default_argument:                                    # long form
          name: {es: Argumento por defecto, en: Default argument}
          definition: {es: ..., en: ...}
          synonyms: {es: [...], en: [...]}
          weight: 2
          depends_on: [parameter]                            # and is_a
      topics: {...}                                          # topics inside it

Topics only order the concepts, and tell the objectives of the outline of the course that they
contribute to, if the map is the one of an outline (outlines/outline_content.py). Problems and pages
cite concepts by their code, the key of each one in concepts (join_concepts()), and the professor of
a section assesses them. Texts are a string, the same in every language, or one per language, in the
locales of the course if it has them, whose first one is the language of the texts that lack the one
of the user (localized(), ConceptMap.text()).

A course may require others, the requisites and corequisites that its study plan tells
(outlines/linked_map.py). Their concepts are known in it: its materials cite them, and its concepts
relate to them, but it assesses only the ones that it defines and the ones of reassess. So a map is
read (load_concept_map()), and then linked with the ones of the courses that it requires
(ConceptMap.link()), which finds the concepts of reassess and of the relations wherever they are
defined: later in the file, or in the map of another course, even of one that requires this one.

The catalog is written by hand, so the map is checked: what is not valid is skipped with a warning
for the professor (content/material_warnings.py), which the problems of the course show, and the
map is bounded, so a mistake never breaks the course. See "Concept maps" in design/readme.adoc """

import collections
import dataclasses
import difflib
import itertools
import re
import typing

from config_file import ConfigError
from problems.problem_config import check_weight, is_valid
from repos.student_repo import NAME_PATTERN

# Most concepts, topics, and relations of a map, and the most levels of topics inside topics
MAX_CONCEPTS = 1000
MAX_TOPICS = 200
MAX_TOPIC_DEPTH = 8
MAX_RELATIONS = 4000
# Most prerequisites of a concept, and the most concepts more general than it whose prerequisites it
# takes (ConceptMap.prerequisites()), so a page finds the ones of many concepts in a short time
MAX_PREREQUISITES = 32
# Most characters of a name and of a definition, the most languages of a text, and the most
# synonyms of a concept in each language
MAX_NAME_LENGTH = 200
MAX_DEFINITION_LENGTH = 2000
MAX_LANGUAGES = 8
MAX_SYNONYMS = 32
# Most warnings of a map that the professor sees, and one more tells how many were left out, so a
# map with a mistake in every concept does not fill the problem pages
MAX_WARNINGS = 20
# Most characters of the :concepts: attribute of a page, codes separated by commas or spaces
MAX_ATTRIBUTE_LENGTH = 4096
# Most similar concepts that the warning about an unknown one suggests, and how similar they are
SIMILAR_CUTOFF = 0.6
# Languages of the texts and the locales of courses, two letters of ISO 639-1, e.g. es or en, as the
# languages of the interface (users.py), so a mistake in a field, e.g. nam: for name:, is not a
# language; and the one of a text that does not have the language of the user in a course without
# locales, DEFAULT_LANGUAGE of users.py
LANGUAGE_PATTERN = re.compile(r'[a-z]{2}')
FALLBACK_LANGUAGE = 'en'
# Kinds of the relations of a concept, the fields with the list of the concepts that it relates to:
# A is_a B (B is more general than A), and A depends_on B (B is a prerequisite of A)
RELATION_TYPES = ('is_a', 'depends_on')
# Fields of a topic, of the long form of a concept, and of a concept of reassess. notes and todo are
# metadata for the authors, which the judge ignores, as in the rest of the catalog
TOPIC_FIELDS = ('name', 'objectives', 'reassess', 'concepts', 'topics', 'notes', 'todo')
CONCEPT_FIELDS = ('name', 'definition', 'synonyms', 'weight', *RELATION_TYPES, 'notes', 'todo')
REASSESS_FIELDS = ('weight', *RELATION_TYPES, 'notes', 'todo')
# Place of the warnings about the map itself, and the key of its include, which no topic of the map
# may have as its code
MAP_PLACE = 'concept_map'
INCLUDE_KEY = 'include'

def check_locales(value) -> list:
    """ Return the value if it is a list of up to MAX_LANGUAGES different languages of the texts of
    a course, the main one first, e.g. ['es', 'en']. Raise ValueError otherwise """
    if (not isinstance(value, list) or not 0 < len(value) <= MAX_LANGUAGES
            or not all(isinstance(code, str) and LANGUAGE_PATTERN.fullmatch(code) for code in value)
            or len(set(value)) < len(value)):
        raise ValueError(value)
    return value

def _string(value, max_length: int) -> str:
    """ Return the value if it is a string with a character that is not a space, of up to
    max_length characters. Raise ValueError otherwise """
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError(value)
    return value

def _by_language(value, check) -> dict:
    """ Return the value if it is an object of up to MAX_LANGUAGES languages (e.g. es, en) whose
    values pass the given check, which returns them. Raise ValueError otherwise """
    if (not isinstance(value, dict) or not value or len(value) > MAX_LANGUAGES
            or not all(isinstance(key, str) and LANGUAGE_PATTERN.fullmatch(key) for key in value)):
        raise ValueError(value)
    return { language: check(text) for language, text in value.items() }

def check_text(value, max_length: int = MAX_NAME_LENGTH) -> str | dict:
    """ Return the value if it is a text of the map: a string (_string()), the same in every
    language, or an object of strings by language, e.g. {'es': 'Ciclo', 'en': 'Loop'}. Raise
    ValueError otherwise """
    if isinstance(value, str):
        return _string(value, max_length)
    return _by_language(value, lambda text: _string(text, max_length))

def _names(value) -> list:
    """ Return the value if it is a list of up to MAX_SYNONYMS names. Raise ValueError otherwise """
    if not isinstance(value, list) or len(value) > MAX_SYNONYMS:
        raise ValueError(value)
    return [_string(name, MAX_NAME_LENGTH) for name in value]

def check_synonyms(value) -> list | dict:
    """ Return the value if it is a list of names, the same in every language, or an object of
    lists of names by language. Raise ValueError otherwise """
    return _names(value) if isinstance(value, list) else _by_language(value, _names)

def _codes(value) -> list:
    """ Return the value if it is a list of texts, codes of concepts or objectives that may not
    exist. Raise ValueError otherwise """
    if not isinstance(value, list) or not all(isinstance(code, str) for code in value):
        raise ValueError(value)
    return value

def localized(text: str | dict, language: str, fallback: str = FALLBACK_LANGUAGE) -> str:
    """ Return a text of the map in the given language (e.g. es), or else in the fallback one (the
    main locale of the course), or else in the first language that it has. A string is the same in
    every language """
    if isinstance(text, str):
        return text
    return text.get(language) or text.get(fallback) or next(iter(text.values()))

@dataclasses.dataclass
class Concept:
    """ A concept of a map: its code (its key in concepts), name, and the code of its topic, and
    its definition, synonyms, and weight in the grade of the concepts of a student. Texts are kept
    as the map writes them (check_text()) """
    code: str
    name: str | dict
    topic: str
    definition: str | dict = ''
    synonyms: list | dict = dataclasses.field(default_factory=list)
    weight: int | float = 1

@dataclasses.dataclass
class Topic:
    """ A topic of a map: its code, name, and level (1 for the topics of the map, 2 for the ones
    inside them...), and the codes of its concepts, the ones that it reassesses first
    (ConceptMap.link()), and the topics inside it, in their order """
    code: str
    name: str | dict
    level: int
    concepts: list = dataclasses.field(default_factory=list)
    topics: list = dataclasses.field(default_factory=list)
    # The concepts of the courses that its course requires that it assesses again, with the weight
    # of each one, or None for the one of the course, as {code: weight}
    reassess: dict = dataclasses.field(default_factory=dict)
    # The codes of the objectives of the outline of the course that it contributes to, or None if
    # it does not tell them, so they are the ones of the topic that contains it
    objectives: list | None = None

class Relation(typing.NamedTuple):
    """ A relation between two concepts, by their codes: source is_a or depends_on target """
    source: str
    type: str
    target: str

class CourseName(typing.NamedTuple):
    """ The course of a map, for the maps of the courses that require it, and for the problems that
    list the courses that they suit: its name, its title, and its key in the catalog, e.g.
    progra1 """
    name: str
    title: str
    key: str = ''

    def is_in(self, courses: list) -> bool:
        """ True if the list of texts written by hand has the course, by its key or its name,
        without regard to case """
        names = { name.casefold() for name in (self.key, self.name) if name }
        return any(course.strip().casefold() in names for course in courses)

class ConceptMap: # pylint: disable=too-many-instance-attributes
    """ The concept map of a course, read from the concept_map of its entry in the catalog
    (load_concept_map()), linked with the maps of the courses that it requires (link()), and the
    warnings of the parts that it skipped. A course without a map has an empty one """

    def __init__(self, locales: list = ()):
        """ An empty map of a course with the given locales (none: any language) """
        # The course of the map, which the reader of the courses sets, CourseName
        self.course = CourseName('', '')
        # Languages of the texts of the course, the main one first, which is the language of the
        # texts that lack the one of the user (FALLBACK_LANGUAGE without them), str[]
        self.locales = list(locales)
        self.fallback = self.locales[0] if self.locales else FALLBACK_LANGUAGE
        # Weight of the concepts of other courses that it reassesses, unless they set theirs
        self.reassess_weight = 1
        # Topics of the first level, in their order, Topic[]
        self.topics = []
        # Concepts that the map defines, by their code, {code: Concept}, and the relations that it
        # declares, without repeated ones, whose concepts may not exist, Relation[]
        self.defined = {}
        self.declared = []
        # Concepts that the course assesses, by their code, in the order of the tree: the ones that
        # each topic reassesses, the ones that it defines, and the topics inside it, {code: Concept}
        self.concepts = {}
        # Concepts that the materials of the course may cite: the ones that the map defines, and
        # then the ones of the maps of the courses that it requires, {code: Concept}
        self.known = {}
        # The courses that the course requires that assess each concept of known that the map does
        # not define, the one that defines it first, {code: tuple of CourseName}
        self.assessed_in = {}
        # Relations between the concepts of known, the ones of the maps of the courses that it
        # requires first, Relation[], and the targets of each concept in each type of them, in the
        # same order, {(code, type): code[]}
        self.relations = []
        self._targets = {}
        # Warnings for the professor, as (code, parameters), at most MAX_WARNINGS
        self.warnings = []
        # Warnings beyond MAX_WARNINGS, which the last one counts, and the codes of the warnings
        # that are given once
        self._hidden_warnings = 0
        self._given = set()
        # The most similar concept of each code that the map does not have, found once
        # (similar()), {code: code or None}
        self._similar = {}

    def text(self, text: str | dict, language: str) -> str:
        """ Return a text of the map in the given language, or else in the main locale of the
        course (localized()) """
        return localized(text, language, self.fallback)

    def name(self, code: str, language: str) -> str:
        """ Return the name of the concept of the given code in the language, or the code if
        neither the map nor the ones of the courses that it requires have it """
        concept = self.known.get(code)
        return self.text(concept.name, language) if concept else code

    def synonyms(self, code: str, language: str) -> list:
        """ Return the synonyms of the concept of the given code in the language, or else in the
        main locale of the course, as its name, or an empty list if it is not known """
        concept = self.known.get(code)
        if not concept:
            return []
        synonyms = concept.synonyms
        if isinstance(synonyms, dict):
            synonyms = synonyms.get(language) or synonyms.get(self.fallback) or []
        return synonyms

    def lacks(self, code: str) -> bool:
        """ Return whether a material that cites the concept of the given code has a mistake: the
        map has concepts, but neither it nor the ones of the courses that it requires have that
        one. Any concept is right in a course without them """
        return bool(self.concepts) and code not in self.known

    def similar(self, code: str) -> str | None:
        """ Return the code of the known concept most similar to a code that is not known, or None
        if none is. Each code is searched once, up to MAX_CONCEPTS codes, since it is compared
        with the first MAX_CONCEPTS known concepts, the ones of the map before the ones of the
        courses that it requires """
        if code not in self._similar:
            if len(self._similar) >= MAX_CONCEPTS:
                return None
            known = list(itertools.islice(self.known, MAX_CONCEPTS))
            matches = difflib.get_close_matches(code, known, 1, SIMILAR_CUTOFF)
            self._similar[code] = matches[0] if matches else None
        return self._similar[code]

    def lack_warning(self, code: str) -> tuple:
        """ Return the warning for the professor about a concept that the map lacks, as (code,
        parameters), with the most similar one of the map, if any """
        similar = self.similar(code)
        if similar:
            return 'similar_concept', { 'concept': code, 'similar': similar }
        return 'unknown_concept', { 'concept': code }

    def prerequisites(self, code: str) -> list:
        """ Return the codes of the concepts that the one of the given code depends on (depends_on),
        its own ones first, and then the ones of the concepts more general than it (is_a), the
        nearest ones first: a counter_loop that is_a loop needs what a loop needs. They are up to
        MAX_PREREQUISITES, once each, without the ones that they depend on """
        found, general = {}, { code: None }
        pending = collections.deque([code])
        while pending and len(found) < MAX_PREREQUISITES:
            current = pending.popleft()
            found.update(dict.fromkeys(self._targets.get((current, 'depends_on'), ())))
            for other in self._targets.get((current, 'is_a'), ()):
                if other not in general and len(general) <= MAX_PREREQUISITES:
                    general[other] = None
                    pending.append(other)
        found.pop(code, None)
        return list(found)[:MAX_PREREQUISITES]

    def walk(self):
        """ Yield the topics of the map in the order of the tree: each topic before the topics
        inside it. The map bounds the levels of its topics (MAX_TOPIC_DEPTH), so its stack is
        bounded too """
        pending = list(reversed(self.topics))
        while pending:
            topic = pending.pop()
            yield topic
            pending.extend(reversed(topic.topics))

    def warn(self, warning: str, /, *, once: bool = False, **params):
        """ Keep the warning of the given code and parameters for the professor, or count it
        beyond MAX_WARNINGS. A warning given once (e.g. a limit) is kept only the first time. The
        code is positional only, so a parameter may be named code too """
        if once:
            if warning in self._given:
                return
            self._given.add(warning)
        if len(self.warnings) < MAX_WARNINGS:
            self.warnings.append((warning, params))
        else:
            self._hidden_warnings += 1

    def link(self, requisites: list = ()):
        """ Complete the map, after it was read, with the maps of the courses that its course
        requires, the nearest ones first, which were read too, linked or not: find the concepts
        that its materials may cite, the ones that its topics reassess, and the concepts of the
        relations, whatever the order in which they were defined. It must be called once """
        self.known = dict(self.defined)
        for other in requisites:
            for code, concept in other.defined.items():
                if code in self.known:
                    self.warn('shared_concept', concept=code)
                else:
                    self.known[code] = concept
        self.link_courses(requisites)
        self.link_concepts()
        self.link_relations(requisites)
        if self._hidden_warnings:
            self.warnings.append(('more_concept_map_warnings', {'count': self._hidden_warnings}))

    def link_courses(self, requisites: list):
        """ Find the courses of the given maps that assess each concept that this map takes from
        them: the one that defines it and the ones that reassess it. If several ones define a code,
        it is of a different concept in each one, so only the course of the known one is kept """
        repeated = set()
        for other in requisites:
            for code in other.defined:
                if code in self.assessed_in:
                    repeated.add(code)
                elif code not in self.defined:
                    self.assessed_in[code] = (other.course,)
        for other in requisites:
            reassessed = { code for topic in other.walk() for code in topic.reassess }
            for code in reassessed - repeated - other.defined.keys():
                if code in self.assessed_in:
                    self.assessed_in[code] += (other.course,)

    def link_concepts(self):
        """ Find the concepts that the course assesses: the known ones that each topic reassesses,
        as concepts of the topic with their weight, or else reassess_weight, and the ones that it
        defines. A concept of reassess that the map defines, or that is not known, or beyond
        MAX_CONCEPTS, is skipped with a warning """
        room = MAX_CONCEPTS - len(self.defined)
        for topic in self.walk():
            again = {}
            for code, weight in topic.reassess.items():
                if code in self.defined:
                    self.warn('repeated_concept', concept=code)
                elif code not in self.known:
                    self.warn('unknown_reassess', concept=code[:64], place=topic.code)
                elif not room:
                    self.warn('too_many_concepts', once=True, count=MAX_CONCEPTS)
                    break
                else:
                    room -= 1
                    again[code] = dataclasses.replace(self.known[code], topic=topic.code,
                        weight=self.reassess_weight if weight is None else weight)
            self.concepts.update(again)
            self.concepts.update({ code: self.defined[code] for code in topic.concepts })
            topic.concepts = [*again, *topic.concepts]

    def link_relations(self, requisites: list):
        """ Keep the relations between known concepts that the maps of the given courses and this
        one declare, once each. The ones of this map with a concept that is not known, and its
        cycles, get a warning; the ones of the other maps are for their courses to fix """
        own = []
        for relation in self.declared:
            if relation.target not in self.known:
                self.warn('unknown_relation_concept', place=relation.source[:64],
                    field=relation.type, concept=relation.target[:64])
            # The concept of reassess that is not known has its warning already
            elif relation.source in self.known:
                own.append(relation)
        others = [relation for other in requisites for relation in other.declared
            if relation.source in self.known and relation.target in self.known]
        self.relations = list(dict.fromkeys(others + own))
        for relation in self.relations:
            self._targets.setdefault((relation.source, relation.type), []).append(relation.target)
        for kind in RELATION_TYPES:
            self.check_cycles(kind, own)

    def check_cycles(self, kind: str, own: list):
        """ Warn about the concepts in cycles of the relations of the given kind, e.g. a depends_on
        b and b depends_on a, which cannot be, if some of the given ones, which this map declares,
        is among them: the concepts that remain after removing again and again the ones without
        relations of that kind to them or from them (Kahn's algorithm in both directions, without
        recursion). The relations stay """
        targets, sources = {}, {}
        for relation in self.relations:
            if relation.type == kind:
                targets.setdefault(relation.source, set()).add(relation.target)
                sources.setdefault(relation.target, set()).add(relation.source)
        remaining = set(targets) | set(sources)
        pending = [code for code in remaining if not targets.get(code) or not sources.get(code)]
        while pending:
            code = pending.pop()
            if code not in remaining:
                continue
            remaining.discard(code)
            for links, back in ((targets, sources), (sources, targets)):
                for other in links.get(code, ()):
                    back[other].discard(code)
                    if other in remaining and not back[other]:
                        pending.append(other)
        if any(relation.type == kind and relation.source in remaining
                and relation.target in remaining for relation in own):
            shown = sorted(remaining)
            text = ', '.join(shown[:10]) + (', ...' if len(shown) > 10 else '')
            self.warn('relation_cycle', type=kind, concepts=text)

class MapReader:
    """ Reads the topics, concepts, and relations of the object of a map in the catalog into an
    empty ConceptMap, which keeps the warnings of the parts that it skips """

    def __init__(self, concept_map: ConceptMap):
        """ The reader of the given map """
        self.map = concept_map
        # The topics read, for MAX_TOPICS
        self._topic_count = 0
        # Languages of texts that are not locales of the course, warned once each
        self._unknown_locales = set()
        # Codes of the concepts that the topics reassess, each one in one topic
        self._reassessed = set()

    def in_locales(self, value, place: str):
        """ Return a text or the synonyms of a topic or concept of the given place without the
        languages that are not locales of the course, with a warning for the first text of each
        one, or None if no language is left. A value that is the same in every language, or one of
        a course without locales, stays as it is """
        if not isinstance(value, dict) or not self.map.locales:
            return value
        for language in value:
            if language not in self.map.locales and language not in self._unknown_locales:
                self._unknown_locales.add(language)
                self.map.warn('unknown_text_locale', language=language, place=place,
                    locales=', '.join(self.map.locales))
        return { language: text for language, text in value.items()
            if language in self.map.locales } or None

    def read(self, value: dict):
        """ Read the topics of the object of a map, by their code, in the map, which must be
        empty. The concepts of other maps, and the relations, are found by link() """
        if INCLUDE_KEY in value:
            self.map.warn('nested_concept_map_include')
            value = { code: topic for code, topic in value.items() if code != INCLUDE_KEY }
        self.map.topics = self.read_topics(value, MAP_PLACE, 1)

    def valid_code(self, code, place: str) -> bool:
        """ True if the key of a topic or concept is a valid code (NAME_PATTERN, as the names of
        materials), or else False with a warning about the topic or map of the given place """
        if isinstance(code, str) and NAME_PATTERN.fullmatch(code):
            return True
        self.map.warn('invalid_concept_code', code=str(code)[:64], place=place)
        return False

    def read_text(self, data: dict, field: str, place: str, max_length: int = MAX_NAME_LENGTH):
        """ Return the text of the field of the object of a topic or concept of the given place,
        or None if it has none or it is not valid, with a warning """
        if data.get(field) is None:
            return None
        try:
            text = check_text(data[field], max_length)
        except ValueError:
            self.map.warn('invalid_concept_map_field', place=place, field=field, kind='map_text')
            return None
        return self.in_locales(text, place)

    def read_topics(self, value, place: str, level: int) -> list:
        """ Return the topics of the given object, by their code, inside the topic of the given
        place (or the map) at the given level, in their order. Topics beyond MAX_TOPICS or
        MAX_TOPIC_DEPTH are skipped with a warning """
        if value is None:
            return []
        if not isinstance(value, dict):
            self.map.warn('invalid_concept_map_field', place=place, field='topics',
                kind='map_topics')
            return []
        if level > MAX_TOPIC_DEPTH:
            self.map.warn('deep_topics', once=True, count=MAX_TOPIC_DEPTH)
            return []
        topics = []
        for code, data in value.items():
            if self._topic_count >= MAX_TOPICS:
                self.map.warn('too_many_topics', once=True, count=MAX_TOPICS)
                break
            if not self.valid_code(code, place):
                continue
            # A topic without fields (e.g. basics: in YAML) has no concepts yet
            data = {} if data is None else data
            if not isinstance(data, dict):
                self.map.warn('invalid_concept_map_field', place=place, field=code,
                    kind='map_topic')
                continue
            self._topic_count += 1
            self.check_fields(data, TOPIC_FIELDS, code)
            topic = Topic(code, self.read_text(data, 'name', code) or code, level)
            topic.objectives = self.read_field(data, 'objectives', code, _codes, 'map_objectives')
            topic.reassess = self.read_reassess(data.get('reassess'), code)
            topic.concepts = self.read_concepts(data.get('concepts'), code)
            # Bounded by MAX_TOPIC_DEPTH, so the recursion cannot run out of stack
            topic.topics = self.read_topics(data.get('topics'), code, level + 1)
            topics.append(topic)
        return topics

    def read_concepts(self, value, topic: str) -> list:
        """ Return the codes of the concepts of the given object, by their code, of the topic of
        the given code, in their order, and define the concepts in the map. A concept that the map
        defines already, or beyond MAX_CONCEPTS, is skipped with a warning """
        if value is None:
            return []
        if not isinstance(value, dict):
            self.map.warn('invalid_concept_map_field', place=topic, field='concepts',
                kind='map_concepts')
            return []
        codes = []
        for code, data in value.items():
            if len(self.map.defined) >= MAX_CONCEPTS:
                self.map.warn('too_many_concepts', once=True, count=MAX_CONCEPTS)
                break
            if not self.valid_code(code, topic):
                continue
            if code in self.map.defined:
                self.map.warn('repeated_concept', concept=code)
                continue
            self.map.defined[code] = self.read_concept(code, data, topic)
            codes.append(code)
        return codes

    def read_concept(self, code: str, data, topic: str) -> Concept:
        """ Return the concept of the given code and value in the topic: nothing, its name (the
        short form), or an object with its fields (the long form), the ones with a field of
        CONCEPT_FIELDS. The fields that are not valid are skipped with a warning, and a concept
        without a valid name is named by its code """
        if not isinstance(data, dict) or not any(field in data for field in CONCEPT_FIELDS):
            name = self.read_text({'name': data}, 'name', code)
            return Concept(code, name or code, topic)
        self.check_fields(data, CONCEPT_FIELDS, code)
        concept = Concept(code, self.read_text(data, 'name', code) or code, topic,
            self.read_text(data, 'definition', code, MAX_DEFINITION_LENGTH) or '')
        synonyms = self.read_field(data, 'synonyms', code, check_synonyms, 'map_synonyms')
        concept.synonyms = self.in_locales(synonyms, code) or []
        weight = self.read_field(data, 'weight', code, check_weight, 'weight')
        if weight is not None:
            concept.weight = weight
        self.read_relations(data, code)
        return concept

    def check_fields(self, data: dict, fields: tuple, place: str):
        """ Warn about the fields of the object of the topic or concept of the given place that are
        not the given ones """
        for field in data:
            if field not in fields:
                self.map.warn('unknown_concept_map_field', place=place, field=str(field)[:64])

    def read_field(self, data: dict, field: str, place: str, check, kind: str):
        """ Return the value of the field of the object of the topic or concept of the given place,
        which the given check returns, or None if it has none or it is not of the given kind of
        value (KIND_TEXTS of content/material_warnings.py), with a warning """
        if data.get(field) is None:
            return None
        try:
            return check(data[field])
        except ValueError:
            self.map.warn('invalid_concept_map_field', place=place, field=field, kind=kind)
            return None

    def read_reassess(self, value, topic: str) -> dict:
        """ Return the concepts of the given list that the topic of the given code assesses again,
        in their order, as {code: weight}, None for the ones without a valid weight. Each item is a
        code, or an object with only the code, whose value has the fields of REASSESS_FIELDS; the
        others are skipped with a warning, which numbers them from 1 """
        if value is None:
            return {}
        if not isinstance(value, list):
            self.map.warn('invalid_concept_map_field', place=topic, field='reassess',
                kind='map_reassess')
            return {}
        weights = {}
        for number, item in enumerate(value, 1):
            # An item with the code and nothing, e.g. "- loop:" in YAML, is the code alone
            code, data = (next(iter(item.items())) if isinstance(item, dict) and len(item) == 1
                else (item, None))
            data = {} if data is None else data
            if not isinstance(code, str) or not isinstance(data, dict):
                self.map.warn('invalid_reassess', number=number, place=topic)
                continue
            if code in self._reassessed:
                self.map.warn('repeated_concept', concept=code[:64])
                continue
            self._reassessed.add(code)
            self.check_fields(data, REASSESS_FIELDS, code[:64])
            weights[code] = self.read_field(data, 'weight', code[:64], check_weight, 'weight')
            self.read_relations(data, code)
        return weights

    def read_relations(self, data: dict, code: str):
        """ Keep the relations that the object of the concept of the given code declares, once
        each: a list of codes of other concepts in each field of RELATION_TYPES. Their concepts are
        found later (link_relations()). Relations beyond MAX_RELATIONS are skipped with a
        warning """
        for kind in RELATION_TYPES:
            codes = self.read_field(data, kind, code[:64], _codes, 'map_codes') or []
            for target in dict.fromkeys(codes):
                if len(self.map.declared) >= MAX_RELATIONS:
                    self.map.warn('too_many_relations', once=True, count=MAX_RELATIONS)
                    return
                self.map.declared.append(Relation(code, kind, target))

def load_concept_map(value, locales: list = (),
        reassess_weight: int | float = 1) -> ConceptMap:
    """ Return the concept map of the concept_map of the entry of a course in the catalog, whose
    texts are in the given locales of the course (none: any language), and which reassesses the
    concepts of other courses with the given weight by default, with the warnings of what it
    skipped, to link it with the ones of the courses that it requires (ConceptMap.link()): an empty
    map without it, with a value that is not an object, or with the error of an include that could
    not be used (courses/course_config.py) """
    concept_map = ConceptMap(locales)
    concept_map.reassess_weight = reassess_weight
    if isinstance(value, ConfigError):
        concept_map.warn('concept_map_include', file=value.params['file'], reason=value.code)
    elif isinstance(value, dict):
        MapReader(concept_map).read(value)
    elif value is not None:
        concept_map.warn('invalid_concept_map')
    return concept_map

# Concepts of materials ----------------------------------------------------------------------------

def entry_concepts(material, value) -> list:
    """ Return the concepts of the entry of a problem or page in the catalog (an unchecked value),
    or an empty list, with a warning for the professor, if they are not valid: the same check as
    the concepts of the configuration file of a problem, up to MAX_INFO_ITEMS texts (codes) of
    up to MAX_INFO_TEXT_LENGTH characters (problems/problem_config.py) """
    if value is None or value == []:
        return []
    if is_valid('concepts', value):
        return value
    material.add_warning('invalid_entry_concepts', {'material': material.name, 'kind': 'names'})
    return []

def attribute_concepts(material, text, file: str) -> list:
    """ Return the codes of the :concepts: attribute of the AsciiDoc file of a page (None without
    it), separated by commas or spaces, e.g. 'stdin, stdout', or an empty list, with a warning,
    if they are not valid as the ones of its entry (entry_concepts()) """
    if text is None:
        return []
    if isinstance(text, str) and len(text) <= MAX_ATTRIBUTE_LENGTH:
        codes = [code for code in re.split(r'[\s,]+', text) if code]
        if is_valid('concepts', codes):
            return codes
    material.add_warning('invalid_page_concepts', {'file': file})
    return []

def unique_concepts(*lists) -> list:
    """ Return the concepts of the given lists, once each, in their order """
    return list(dict.fromkeys(code for codes in lists for code in codes))

def join_concepts(material, *lists) -> list:
    """ Return the concepts of the given lists of a problem or page (e.g. the ones of its entry in
    the catalog and of its own file, already checked), once each, in their order. If the concept
    map of its course has concepts, the ones that it does not have get a warning for the
    professor, with the most similar code of the map, if any, but they stay: a course without a
    map shows them as they are written """
    concepts = unique_concepts(*lists)
    concept_map = material.get_course().concept_map
    if concept_map:
        for code in concepts:
            if concept_map.lacks(code):
                material.add_warning(*concept_map.lack_warning(code))
    return concepts
