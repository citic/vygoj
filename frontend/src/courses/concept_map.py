""" The concept map of a course: the concepts that its students learn, ordered in a tree of topics,
and the relations between them (#228). The entry of the course in the catalog sets it in
concept_map, e.g. in YAML:

    concept_map:
      topics:
        subroutines:
          name: {es: Subrutinas, en: Subroutines}
          concepts:
            parameter: {es: Parámetro, en: Parameter}          # short form: its name
            pass_by_reference:                                 # long form
              name: {es: Paso por referencia, en: Pass by reference}
              definition: {es: ..., en: ...}
              synonyms: {es: [...], en: [...]}
              weight: 2
          topics: {...}                                        # topics inside it
      relations:
        - {from: pass_by_reference, type: depends_on, to: indirection_data_type}

Topics only order the concepts. Problems and pages cite concepts by their code, the key of each one
in concepts (join_concepts()), and the professor of a section assesses them. Texts are a string,
the same in every language, or one per language, in the locales of the course if it has them,
whose first one is the language of the texts that lack the one of the user (localized(),
ConceptMap.text()). The catalog is written by hand, so
read_concept_map() checks the map: what is not valid is skipped with a warning for the professor
(content/material_warnings.py), which the problems of the course show, and the map is bounded, so
a mistake never breaks the course. See "Concept maps" in design/readme.adoc """

import dataclasses
import difflib
import re

from problems.problem_config import check_weight, is_valid
from repos.student_repo import NAME_PATTERN

# Most concepts, topics, and relations of a map, and the most levels of topics inside topics
MAX_CONCEPTS = 1000
MAX_TOPICS = 200
MAX_TOPIC_DEPTH = 8
MAX_RELATIONS = 4000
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
# Kinds of the relations between concepts: A is_a B (B is more general than A), and A depends_on B
# (B is a prerequisite of A)
RELATION_TYPES = ('is_a', 'depends_on')
RELATION_FIELDS = ('from', 'type', 'to')
# Fields of the map, of a topic, and of the long form of a concept. notes and todo are metadata
# for the authors, which the judge ignores, as in the rest of the catalog
MAP_FIELDS = ('topics', 'relations', 'notes', 'todo')
TOPIC_FIELDS = ('name', 'concepts', 'topics', 'notes', 'todo')
CONCEPT_FIELDS = ('name', 'definition', 'synonyms', 'weight', 'notes', 'todo')
# Place of the warnings about the fields of the map itself
MAP_PLACE = 'concept_map'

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
    inside them...), and the codes of its concepts and the topics inside it, in their order """
    code: str
    name: str | dict
    level: int
    concepts: list = dataclasses.field(default_factory=list)
    topics: list = dataclasses.field(default_factory=list)

class ConceptMap:
    """ The concept map of a course, read from the concept_map of its entry in the catalog
    (read_concept_map()), with the warnings of the parts that it skipped. A course without a map
    has an empty one """

    def __init__(self, locales: list = ()):
        """ An empty map of a course with the given locales (none: any language) """
        # Languages of the texts of the course, the main one first, which is the language of the
        # texts that lack the one of the user (FALLBACK_LANGUAGE without them), str[]
        self.locales = list(locales)
        self.fallback = self.locales[0] if self.locales else FALLBACK_LANGUAGE
        # Topics of the first level, in their order, Topic[]
        self.topics = []
        # Concepts by their code, in the order of the tree: the concepts of each topic before the
        # topics inside it, {code: Concept}
        self.concepts = {}
        # Relations between concepts, without repeated ones, as the map writes them:
        # [{'from': code, 'type': one of RELATION_TYPES, 'to': code}]
        self.relations = []
        # Warnings for the professor, as (code, parameters), at most MAX_WARNINGS
        self.warnings = []
        # Warnings beyond MAX_WARNINGS, which the last one counts, the codes of the warnings that
        # are given once, and the topics read, for MAX_TOPICS
        self._hidden_warnings = 0
        self._given = set()
        self._topic_count = 0
        # The most similar concept of each code that the map does not have, found once
        # (similar()), {code: code or None}
        self._similar = {}
        # Languages of texts that are not locales of the course, warned once each
        self._unknown_locales = set()

    def text(self, text: str | dict, language: str) -> str:
        """ Return a text of the map in the given language, or else in the main locale of the
        course (localized()) """
        return localized(text, language, self.fallback)

    def name(self, code: str, language: str) -> str:
        """ Return the name of the concept of the given code in the language, or the code if the
        map does not have it """
        concept = self.concepts.get(code)
        return self.text(concept.name, language) if concept else code

    def synonyms(self, code: str, language: str) -> list:
        """ Return the synonyms of the concept of the given code in the language, or else in the
        main locale of the course, as its name, or an empty list if the map does not have it """
        concept = self.concepts.get(code)
        if not concept:
            return []
        synonyms = concept.synonyms
        if isinstance(synonyms, dict):
            synonyms = synonyms.get(language) or synonyms.get(self.fallback) or []
        return synonyms

    def lacks(self, code: str) -> bool:
        """ Return whether a material that cites the concept of the given code has a mistake: the
        map has concepts, but not that one. Any concept is right in a course without them """
        return bool(self.concepts) and code not in self.concepts

    def similar(self, code: str) -> str | None:
        """ Return the code of the concept of the map most similar to a code that it does not
        have, or None if none is. Each code is searched once, up to MAX_CONCEPTS codes, since it is
        compared with every concept of the map """
        if code not in self._similar:
            if len(self._similar) >= MAX_CONCEPTS:
                return None
            matches = difflib.get_close_matches(code, self.concepts, 1, SIMILAR_CUTOFF)
            self._similar[code] = matches[0] if matches else None
        return self._similar[code]

    def lack_warning(self, code: str) -> tuple:
        """ Return the warning for the professor about a concept that the map lacks, as (code,
        parameters), with the most similar one of the map, if any """
        similar = self.similar(code)
        if similar:
            return 'similar_concept', { 'concept': code, 'similar': similar }
        return 'unknown_concept', { 'concept': code }

    def walk(self):
        """ Yield the topics of the map in the order of the tree: each topic before the topics
        inside it. The map bounds the levels of its topics (MAX_TOPIC_DEPTH), so its stack is
        bounded too """
        pending = list(reversed(self.topics))
        while pending:
            topic = pending.pop()
            yield topic
            pending.extend(reversed(topic.topics))

    def in_locales(self, value, place: str):
        """ Return a text or the synonyms of a topic or concept of the given place without the
        languages that are not locales of the course, with a warning for the first text of each
        one, or None if no language is left. A value that is the same in every language, or one of
        a course without locales, stays as it is """
        if not isinstance(value, dict) or not self.locales:
            return value
        for language in value:
            if language not in self.locales and language not in self._unknown_locales:
                self._unknown_locales.add(language)
                self.warn('unknown_text_locale', language=language, place=place,
                    locales=', '.join(self.locales))
        return { language: text for language, text in value.items()
            if language in self.locales } or None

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

    def read(self, value: dict):
        """ Read the topics and relations of the object of a map, which must be empty """
        for field in value:
            if field not in MAP_FIELDS:
                self.warn('unknown_concept_map_field', place=MAP_PLACE, field=str(field)[:64])
        self.topics = self.read_topics(value.get('topics'), MAP_PLACE, 1)
        self.read_relations(value.get('relations'))
        for kind in RELATION_TYPES:
            self.check_cycles(kind)
        if self._hidden_warnings:
            self.warnings.append(('more_concept_map_warnings', {'count': self._hidden_warnings}))

    def valid_code(self, code, place: str) -> bool:
        """ True if the key of a topic or concept is a valid code (NAME_PATTERN, as the names of
        materials), or else False with a warning about the topic or map of the given place """
        if isinstance(code, str) and NAME_PATTERN.fullmatch(code):
            return True
        self.warn('invalid_concept_code', code=str(code)[:64], place=place)
        return False

    def read_text(self, data: dict, field: str, place: str, max_length: int = MAX_NAME_LENGTH):
        """ Return the text of the field of the object of a topic or concept of the given place,
        or None if it has none or it is not valid, with a warning """
        if data.get(field) is None:
            return None
        try:
            text = check_text(data[field], max_length)
        except ValueError:
            self.warn('invalid_concept_map_field', place=place, field=field, kind='map_text')
            return None
        return self.in_locales(text, place)

    def read_topics(self, value, place: str, level: int) -> list:
        """ Return the topics of the given object, by their code, inside the topic of the given
        place (or the map) at the given level, in their order. Topics beyond MAX_TOPICS or
        MAX_TOPIC_DEPTH are skipped with a warning """
        if value is None:
            return []
        if not isinstance(value, dict):
            self.warn('invalid_concept_map_field', place=place, field='topics', kind='map_topics')
            return []
        if level > MAX_TOPIC_DEPTH:
            self.warn('deep_topics', once=True, count=MAX_TOPIC_DEPTH)
            return []
        topics = []
        for code, data in value.items():
            if self._topic_count >= MAX_TOPICS:
                self.warn('too_many_topics', once=True, count=MAX_TOPICS)
                break
            if not self.valid_code(code, place):
                continue
            # A topic without fields (e.g. basics: in YAML) has no concepts yet
            data = {} if data is None else data
            if not isinstance(data, dict):
                self.warn('invalid_concept_map_field', place=place, field=code, kind='map_topic')
                continue
            self._topic_count += 1
            for field in data:
                if field not in TOPIC_FIELDS:
                    self.warn('unknown_concept_map_field', place=code, field=str(field)[:64])
            topic = Topic(code, self.read_text(data, 'name', code) or code, level)
            topic.concepts = self.read_concepts(data.get('concepts'), code)
            # Bounded by MAX_TOPIC_DEPTH, so the recursion cannot run out of stack
            topic.topics = self.read_topics(data.get('topics'), code, level + 1)
            topics.append(topic)
        return topics

    def read_concepts(self, value, topic: str) -> list:
        """ Return the codes of the concepts of the given object, by their code, of the topic of
        the given code, in their order, and keep the concepts in the map. A concept that the map
        has already, or beyond MAX_CONCEPTS, is skipped with a warning """
        if value is None:
            return []
        if not isinstance(value, dict):
            self.warn('invalid_concept_map_field', place=topic, field='concepts',
                kind='map_concepts')
            return []
        codes = []
        for code, data in value.items():
            if len(self.concepts) >= MAX_CONCEPTS:
                self.warn('too_many_concepts', once=True, count=MAX_CONCEPTS)
                break
            if not self.valid_code(code, topic):
                continue
            if code in self.concepts:
                self.warn('repeated_concept', concept=code)
                continue
            self.concepts[code] = self.read_concept(code, data, topic)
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
        for field in data:
            if field not in CONCEPT_FIELDS:
                self.warn('unknown_concept_map_field', place=code, field=str(field)[:64])
        concept = Concept(code, self.read_text(data, 'name', code) or code, topic,
            self.read_text(data, 'definition', code, MAX_DEFINITION_LENGTH) or '')
        for field, check, kind in (('synonyms', check_synonyms, 'map_synonyms'),
                ('weight', check_weight, 'weight')):
            if data.get(field) is not None:
                try:
                    setattr(concept, field, check(data[field]))
                except ValueError:
                    self.warn('invalid_concept_map_field', place=code, field=field,
                        kind=kind)
        concept.synonyms = self.in_locales(concept.synonyms, code) or []
        return concept

    def read_relations(self, value):
        """ Keep the relations of the given list that are valid, once each: objects with from,
        type (one of RELATION_TYPES), and to, between two concepts of the map. The others are
        skipped with a warning, which numbers them from 1 """
        if value is None:
            return
        if not isinstance(value, list):
            self.warn('invalid_concept_map_field', place=MAP_PLACE, field='relations',
                kind='map_relations')
            return
        found = set()
        for number, relation in enumerate(value, 1):
            if number > MAX_RELATIONS:
                self.warn('too_many_relations', once=True, count=MAX_RELATIONS)
                break
            if (not isinstance(relation, dict)
                    or not all(isinstance(relation.get(field), str) for field in RELATION_FIELDS)
                    or relation['type'] not in RELATION_TYPES):
                self.warn('invalid_relation', number=number)
                continue
            unknown = [relation[end] for end in ('from', 'to')
                if relation[end] not in self.concepts]
            if unknown:
                self.warn('unknown_relation_concept', number=number, concept=unknown[0][:64])
                continue
            key = tuple(relation[field] for field in RELATION_FIELDS)
            if key not in found:
                found.add(key)
                self.relations.append({ field: relation[field] for field in RELATION_FIELDS })

    def check_cycles(self, kind: str):
        """ Warn about the concepts in cycles of the relations of the given kind, e.g. a depends_on
        b and b depends_on a, which cannot be: the concepts that remain after removing again and
        again the ones without relations of that kind to them or from them (Kahn's algorithm in
        both directions, without recursion). The relations stay """
        targets, sources = {}, {}
        for relation in self.relations:
            if relation['type'] == kind:
                targets.setdefault(relation['from'], set()).add(relation['to'])
                sources.setdefault(relation['to'], set()).add(relation['from'])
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
        if remaining:
            shown = sorted(remaining)
            text = ', '.join(shown[:10]) + (', ...' if len(shown) > 10 else '')
            self.warn('relation_cycle', type=kind, concepts=text)

def read_concept_map(value, locales: list = ()) -> ConceptMap:
    """ Return the concept map of the concept_map of the entry of a course in the catalog, whose
    texts are in the given locales of the course (none: any language), with the warnings of what it
    skipped: an empty map without it, or with a value that is not an object """
    concept_map = ConceptMap(locales)
    if value is not None:
        if isinstance(value, dict):
            concept_map.read(value)
        else:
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
