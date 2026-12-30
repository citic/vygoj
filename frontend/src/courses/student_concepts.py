""" The concepts of the concept map of a course with the assessments of a student in a section
(#228), read only: the rows of their table, in the tree of the topics of the map, each concept with
its definition and the state of its assessments, and the total row. The Concepts tab of the course
page shows them to the student, with the notes for the student and never the ones for the
professor, which stay in the server (NOTES), and the page of the student for the professor of
their section extends them (EditableConcepts of courses/section_student.py), with every note. They
also give the grade of the student in the section (courses/section_grade.py), which the course page,
the card of the course in the home page, and the page of the student show. See "Assessment of
concepts" in design/readme.adoc """
import datetime
import functools

from flask_babel import get_locale

from courses.concept_assessment import (ConceptAssessment, ConceptRecord, concepts_grade,
    grade_view)
from courses.concept_map import Concept, ConceptMap
from courses.concept_prerequisites import FAILED, OUTSIDE, prerequisites_to_review
from courses.material_points import normal_points, some_attempted, weighted_progress
from courses.rubric import DISCRETE, Rubric
from courses.section_grade import COMPONENT_WEIGHTS, grade_summary
from courses.student_tasks import rubric_view

def criterion_columns(rubric: Rubric) -> list:
    """ Return the criteria of the rubric of the concepts for the columns of their table
    (rubric_view()), with the texts of the values that a field of a discrete scale takes (values,
    None in a continuous one), and whether they are integers, as its field takes them """
    columns = rubric_view(rubric)['criteria']
    for column in columns:
        discrete = column['kind'] == DISCRETE
        column['values'] = [level['text'] for level in column['levels']] if discrete else None
        column['integers'] = discrete and all(level['value'].is_integer()
            for level in column['levels'])
    return columns

class StudentConcepts:
    """ The concepts of the course of a student of a section, with their assessments, read only """

    # The notes of the assessments that the page shows: only the ones for the student
    NOTES = ('student_notes',)

    def __init__(self, course, user_id: int | None, section_code: str, rubric: Rubric,
            records: dict = None):
        """ The concepts of the version of the course (vyg.Course), with the assessments of the
        user of the given id in the section of the given code, none without a user nor concepts,
        assessed with the given rubric (concepts_rubric()). The assessments are the given records
        ({concept code: ConceptRecord}), if they were loaded with the ones of other students """
        self.course = course
        self.rubric = rubric
        self.concept_map = course.concept_map or ConceptMap()
        self.records = records or {}
        if records is None and user_id is not None and self.concept_map.concepts:
            self.records = ConceptAssessment.of_student(user_id, course.name, section_code)

    @functools.cached_property
    def language(self) -> str:
        """ The language of the user for the texts of the map, only asked by the pages: the grades
        are also calculated without a request (make grades) """
        return str(get_locale())

    def has_concepts(self) -> bool:
        """ Return whether the map of the course has concepts """
        return bool(self.concept_map.concepts)

    def table(self) -> dict:
        """ Return the table of the concepts for the page: its rows, its total row, and the
        criteria of the rubric of the assessments, in the order of its columns """
        return { 'rows': self.rows(), 'total': self.total(),
            'criteria': criterion_columns(self.rubric) }

    def rows(self) -> list:
        """ Return the rows of the table of concepts, in the order of the tree of the map: each
        topic, its concepts, and then the topics inside it, with their level (1 for the topics of
        the map), as {'topic': True, 'code', 'name', 'level'} and {'topic': False, 'code', 'name',
        'definition', 'level', 'weight', 'state', 'suggestion', 'requisites_url'}, its texts in the
        language of the user """
        rows = []
        for topic in self.concept_map.walk():
            rows.append({ 'topic': True, 'code': topic.code, 'level': topic.level,
                'name': self.concept_map.text(topic.name, self.language) })
            for code in topic.concepts:
                concept = self.concept_map.concepts[code]
                rows.append({ 'topic': False, 'code': code, 'level': topic.level,
                    'name': self.concept_map.text(concept.name, self.language),
                    'definition': self.concept_map.text(concept.definition, self.language),
                    'weight': concept.weight, 'state': self.state(concept),
                    'suggestion': self.suggestion(code),
                    'requisites_url': self.requisites_url(code) })
        return rows

    def requisites_url(self, code: str) -> str | None: # pylint: disable=unused-argument
        """ Return the URL of the assessments of the student in the concept of the given code in the
        courses that this one requires, or None if there are none. The student reads them in the
        pages of those courses, so only the page for the professor has them (EditableConcepts) """
        return None

    def suggestion(self, code: str) -> dict | None:
        """ Return the prerequisites that the student should review before the concept of the given
        code, for the page (concept_prerequisites.py), as {'code', 'prerequisites': [{'code',
        'name', 'state', 'achievement', 'requisites_url'}]}, with the achievement that the table
        shows only for the ones that fail, and the URL only for the ones without a row in it, or
        None if there is nothing to suggest. Without prerequisites, the student achieved all of
        them """
        found = prerequisites_to_review(code, self.concept_map, self.records, self.rubric)
        return None if found is None else { 'code': code, 'prerequisites': [{ 'code': other,
            'name': self.concept_map.name(other, self.language), 'state': state,
            'achievement': grade_view(self.record(other).achievement(self.rubric))
                if state == FAILED else None,
            'requisites_url': self.requisites_url(other) if state == OUTSIDE else None }
            for other, state in found] }

    def suggestions(self) -> list:
        """ Return the suggestions of the concepts that have one, in the order of the table """
        found = (self.suggestion(code) for code in self.concept_map.concepts)
        return [suggestion for suggestion in found if suggestion is not None]

    def record(self, code: str) -> ConceptRecord:
        """ Return the assessments of the concept of the given code, or an empty record """
        return self.records.setdefault(code, ConceptRecord())

    def state(self, concept: Concept) -> dict:
        """ Return the state of the assessments of the concept for the page: their history in the
        order of their dates, the values of earlier assessments that count for the criteria that
        the last one has not recorded, with their time (inherited, None for the other criteria),
        and the achievement of the concept """
        record = self.record(concept.code)
        latest = record.latest()
        inherited = [None] * len(self.rubric.criteria)
        for position, (value, assessment) in record.last_values().items():
            if assessment is not latest and position < len(inherited):
                inherited[position] = { 'value': normal_points(value),
                    'time': assessment.created.isoformat() }
        return {
            'concept': concept.code,
            'history': [self.view(assessment) for assessment in record.assessments],
            'inherited': inherited,
            'achievement': grade_view(record.achievement(self.rubric)),
        }

    def view(self, assessment: ConceptAssessment) -> dict:
        """ Return an assessment for the page: its id, its time, which the page shows in the time
        zone of the browser, or in UTC without scripts, the value of each criterion of the rubric,
        None without it, and its notes of NOTES """
        created = assessment.created.astimezone(datetime.timezone.utc)
        count = len(self.rubric.criteria)
        values = ((assessment.criterion_values or []) + [None] * count)[:count]
        return { 'id': assessment.id, 'time': assessment.created.isoformat(),
            'utc': created.strftime('%Y-%m-%d %H:%M UTC'),
            'criteria': [None if value is None else normal_points(value) for value in values],
            **{ notes: getattr(assessment, notes) for notes in self.NOTES } }

    def total(self) -> dict | None:
        """ Return the grade of the concepts of the student, and of each criterion, for the last
        row of the table, with two decimals, or None if the concepts of the map weigh nothing. It
        is a gray 0 while no concept that weighs has values, not a failure """
        grade = concepts_grade(self.concept_map, self.records, self.rubric)
        attempted = self.concepts_attempted()
        return grade and { 'achievement': grade_view(grade['achievement'], 2, attempted),
            'criteria': [grade_view(value, 2, attempted) for value in grade['criteria']] }

    def concepts_attempted(self) -> bool:
        """ Return whether some concept of the map that weighs has values """
        return any(concept.weight > 0 and code in self.records
            and self.records[code].achievement(self.rubric) is not None
            for code, concept in self.concept_map.concepts.items())

    def grade(self, grades: dict, material_weights: dict, weights: tuple = COMPONENT_WEIGHTS,
            names: dict = None, tasks: dict = None) -> dict:
        """ Return the grade of the student in the section for the pages (grade_summary()), from
        the grades of its components (component_grades()), and their weights and names
        (AssessmentScheme.component_weights() and component_names()) """
        return grade_summary(*self.component_grades(grades, material_weights, weights, tasks),
            weights, names)

    def component_grades(self, grades: dict, material_weights: dict,
            weights: tuple = COMPONENT_WEIGHTS, tasks: dict = None) -> tuple:
        """ Return the grades of the student in the components of the assessment scheme of the
        section, and whether they attempted something of each one, as ({key: percentage, or None if
        the course does not have it}, {key: bool}), from their grades in the problems and pages of
        the course and the weight of each one ({name: value}), and the grades of the components of
        tasks ({key: (grade, attempted)}, StudentTasks.component_grades(), #229): the progress in
        the exercises, as the course page shows it, the grade of the concepts, and the grades of
        the components of tasks """
        concepts = concepts_grade(self.concept_map, self.records, self.rubric)
        components = { key: 0.0 for key, _ in weights }
        attempted = { key: False for key in components }
        components.update(exercises=weighted_progress(grades, material_weights),
            concepts=concepts and concepts['achievement'])
        attempted.update(exercises=some_attempted(grades, material_weights),
            concepts=self.concepts_attempted())
        for key, (grade, some) in (tasks or {}).items():
            components[key], attempted[key] = grade, some
        return components, attempted
