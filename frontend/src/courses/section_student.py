""" The page of a student of a section for its professor (#228): the concepts of the concept map of
the version of the course that the section shows, in the tree of their topics, with the
assessments of the student, which the professor records there with dynamic assessment
(courses/concept_assessment.py). Only the professor of the course opens it, for the students of the
section (StudentReview.find()), and every change saves itself: a level or a note changes the open
assessment of its concept, or opens the first one, and [+] opens a new one after the last one
closed. See "Assessment of concepts" in design/readme.adoc """
import datetime

import flask
from flask_babel import get_locale, gettext

from activity_log import log_event
from courses.concept_assessment import (DEFAULT_SCALE, DIMENSIONS, AssessmentScale,
    ConceptAssessment, ConceptRecord, check_fields, concepts_grade, grade_view)
from courses.concept_map import Concept, ConceptMap, localized
from courses.student_review import StudentReview
from db import db

class StudentConcepts:
    """ The concepts of the course of a student of a section, with their assessments """

    def __init__(self, review: StudentReview, scale: AssessmentScale = DEFAULT_SCALE):
        """ The concepts of the student of the review, in the version of the course of their
        section, assessed with the given scale """
        self.review = review
        self.scale = scale
        self.concept_map = review.course.concept_map or ConceptMap()
        self.records = ConceptAssessment.of_student(review.student.id, review.course.name,
            review.section_code)
        self.language = str(get_locale())

    def concept(self, code: str) -> Concept:
        """ Return the concept of the given code, or stop the request with 404 if the map does not
        have it """
        concept = self.concept_map.concepts.get(code)
        if concept is None:
            flask.abort(404)
        return concept

    def rows(self) -> list:
        """ Return the rows of the table of concepts, in the order of the tree of the map: each
        topic, its concepts, and then the topics inside it, with their level (1 for the topics of
        the map), as {'topic': True, 'code', 'name', 'level'} and {'topic': False, 'code', 'name',
        'level', 'weight', 'state'} """
        rows = []
        # The map bounds the levels of its topics (MAX_TOPIC_DEPTH), so the stack is bounded too
        pending = list(reversed(self.concept_map.topics))
        while pending:
            topic = pending.pop()
            rows.append({ 'topic': True, 'code': topic.code, 'level': topic.level,
                'name': localized(topic.name, self.language) })
            for code in topic.concepts:
                concept = self.concept_map.concepts[code]
                rows.append({ 'topic': False, 'code': code, 'level': topic.level,
                    'name': localized(concept.name, self.language), 'weight': concept.weight,
                    'state': self.state(concept) })
            pending.extend(reversed(topic.topics))
        return rows

    def record(self, code: str) -> ConceptRecord:
        """ Return the assessments of the concept of the given code, or an empty record """
        return self.records.setdefault(code, ConceptRecord())

    def state(self, concept: Concept) -> dict:
        """ Return the state of the assessments of the concept for the page: their history in the
        order of their dates, whether the professor may change the last one (or the first one,
        which they start by typing), whether [+] may open a new one, the levels of earlier
        assessments that count for the dimensions that the last one has not recorded, with their
        time, and the achievement of the concept """
        record = self.record(concept.code)
        latest = record.latest()
        is_open = latest is not None and latest.is_open(self.scale)
        return {
            'concept': concept.code,
            'history': [assessment_view(assessment) for assessment in record.assessments],
            'editable': latest is None or is_open,
            'can_open': latest is not None and not is_open,
            'inherited': { dimension: { 'level': level, 'time': assessment.created.isoformat() }
                for dimension, (level, assessment) in record.last_levels().items()
                if assessment is not latest },
            'achievement': grade_view(record.achievement(self.scale)),
        }

    def total(self) -> dict | None:
        """ Return the grade of the concepts of the student, and of each dimension, for the last
        row of the table, with two decimals, or None if the concepts of the map weigh nothing. It
        is a gray 0 while no concept that weighs has levels, not a failure """
        grade = concepts_grade(self.concept_map, self.records, self.scale)
        attempted = any(concept.weight > 0 and code in self.records
            and self.records[code].achievement(self.scale) is not None
            for code, concept in self.concept_map.concepts.items())
        return grade and { name: grade_view(value, 2, attempted) for name, value in grade.items() }

    def answer(self, concept: Concept) -> dict:
        """ Return the answer of a change of the assessments of the concept: its state and the
        total row of the table """
        return { 'state': self.state(concept), 'total': self.total() }

    def log(self, assessment: ConceptAssessment, changed: list, new: bool):
        """ Log the change of the assessment, with the student, the concept, whether the
        assessment is new, its levels after the change, and which notes changed, never their
        text """
        log_event('concept_assess', { 'assessed_user_id': self.review.student.id,
            'concept': assessment.concept_code, 'assessment_id': assessment.id, 'new': new,
            **{ dimension: assessment.level(dimension) for dimension in DIMENSIONS },
            'notes': [field for field in changed if field.endswith('_notes')] },
            course=self.review.course.name, section_code=self.review.section_code)

    def start(self, concept: Concept) -> ConceptAssessment:
        """ Return a new empty assessment of the concept, in its record and in the session """
        assessment = ConceptAssessment.start(self.review.student.id, self.review.course.name,
            self.review.section_code, concept.code)
        self.record(concept.code).assessments.append(assessment)
        return assessment

def assessment_view(assessment: ConceptAssessment) -> dict:
    """ Return an assessment for the page: its id, its time, which the page shows in the time zone
    of the browser, or in UTC without scripts, its levels, and its notes """
    created = assessment.created.astimezone(datetime.timezone.utc)
    return { 'id': assessment.id, 'time': assessment.created.isoformat(),
        'utc': created.strftime('%Y-%m-%d %H:%M UTC'),
        **{ dimension: assessment.level(dimension) for dimension in DIMENSIONS },
        'student_notes': assessment.student_notes, 'professor_notes': assessment.professor_notes }

class SectionStudentController:
    """ The routes of the page of a student of a section (main.py), which check that the logged
    user is the professor of the section and the user its student (StudentReview.find()) """

    @staticmethod
    def show(section_id: int, user_id: int):
        """ Show the page of the student, and log the visit with the id of the student """
        review = StudentReview.find(section_id, user_id)
        log_event('visit', { 'review_user_id': review.student.id }, course=review.course.name,
            section_code=review.section_code)
        concepts = StudentConcepts(review)
        return flask.render_template('section_student.html', it={
            'user': flask.session.get('user'),
            'title': review.student_name(),
            'breadcrumbs': [
                { 'href': flask.url_for('get_index', _anchor='taught_courses'),
                    'text': review.course.name },
                { 'href': review.back_url(), 'text': review.section_code },
                { 'href': flask.url_for('get_section_student', section_id=section_id,
                    user_id=user_id), 'text': review.student.username },
            ],
            'review': review,
            'rows': concepts.rows(),
            'total': concepts.total(),
            'dimensions': DIMENSIONS,
            'scale': concepts.scale,
            # The weight of each dimension in the achievement of a concept, as a percentage
            'weights': [(dimension, f'{round(100 * weight, 1):g}')
                for dimension, weight in concepts.scale.weights().items()],
        })

    @staticmethod
    def save(section_id: int, user_id: int, concept_code: str):
        """ Change the fields of the JSON body in the open assessment of the concept, or in a new
        one if the concept has none, and answer its state, or 409 with it if its last assessment
        closed, or 400 if the fields are not valid """
        concepts = StudentConcepts(StudentReview.find(section_id, user_id))
        concept = concepts.concept(concept_code)
        try:
            fields = check_fields(flask.request.get_json(silent=True))
        except ValueError:
            return { 'error': gettext('The values of the assessment are not valid.') }, 400
        assessment = concepts.record(concept.code).latest()
        new = assessment is None
        if new:
            assessment = concepts.start(concept)
        elif not assessment.is_open(concepts.scale):
            return { **concepts.answer(concept), 'error': gettext('The last assessment of this '
                'concept closed: press + to start a new one.') }, 409
        changed = assessment.change(fields)
        if not (changed or new):
            return concepts.answer(concept)
        db.session.commit()
        concepts.log(assessment, changed, new)
        return concepts.answer(concept)

    @staticmethod
    def open_new(section_id: int, user_id: int, concept_code: str):
        """ Open a new empty assessment of the concept, unless its last one is still open, and
        answer its state """
        concepts = StudentConcepts(StudentReview.find(section_id, user_id))
        concept = concepts.concept(concept_code)
        latest = concepts.record(concept.code).latest()
        if latest is None or not latest.is_open(concepts.scale):
            assessment = concepts.start(concept)
            db.session.commit()
            concepts.log(assessment, [], True)
        return concepts.answer(concept)
