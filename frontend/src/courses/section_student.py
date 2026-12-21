""" The page of a student of a section for its professor (#228): the concepts of the concept map of
the version of the course that the section shows, in the tree of their topics, with the
assessments of the student, which the professor records there with dynamic assessment
(courses/concept_assessment.py). Only the professor of the course opens it, for the students of the
section (StudentReview.find()), and every change saves itself: a level or a note changes the open
assessment of its concept, or opens the first one, and [+] opens a new one after the last one
closed. Its table is the one of the Concepts tab of the course page (courses/student_concepts.py),
with fields, and the notes for the professor. The page also shows the grade of the student in the
section (courses/section_grade.py). See "Assessment of concepts" in design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from courses.concept_assessment import (DIMENSIONS, NOTE_FIELDS, ConceptAssessment,
    check_fields)
from courses.concept_map import Concept
from courses.course_controller import CourseController
from courses.section_controller import SectionController
from courses.student_concepts import StudentConcepts
from courses.student_review import StudentReview
from db import db
from users import Progress

class EditableConcepts(StudentConcepts):
    """ The concepts of the course of a student of a section, with their assessments, which the
    professor of the section changes, with every note """

    NOTES = NOTE_FIELDS

    def __init__(self, review: StudentReview):
        """ The concepts of the student of the review, in the version of the course of their
        section, assessed with the assessment scheme of the section """
        self.scheme = review.section.assessment_scheme
        super().__init__(review.course, review.student.id, review.section_code,
            self.scheme.scale())
        self.review = review

    def concept(self, code: str) -> Concept:
        """ Return the concept of the given code, or stop the request with 404 if the map does not
        have it """
        concept = self.concept_map.concepts.get(code)
        if concept is None:
            flask.abort(404)
        return concept

    def state(self, concept: Concept) -> dict:
        """ Return the state of the assessments of the concept for the page (StudentConcepts), and
        whether the professor may change the last one (or the first one, which they start by
        typing), whether [+] may open a new one, and the seconds until the last one closes while
        it is open (None otherwise), so the page closes it then """
        latest = self.record(concept.code).latest()
        seconds_left = latest.seconds_left(self.scale) if latest is not None else 0
        is_open = seconds_left > 0
        return { **super().state(concept),
            'editable': latest is None or is_open,
            'can_open': latest is not None and not is_open,
            'closes_in': round(seconds_left, 1) if is_open else None }

    def student_grade(self) -> dict:
        """ Return the grade of the student in the section, which the page shows below their name,
        as the card of the course in the home page shows it to them (StudentConcepts.grade()),
        weighed by the assessment scheme of the section """
        review = self.review
        grades = Progress.of_users(review.course.name, review.section_code,
            [review.student.id]).get(review.student.id, {})
        return self.grade(grades, CourseController.material_points(review.course),
            self.scheme.component_weights(), self.scheme.component_names())

    def answer(self, concept: Concept) -> dict:
        """ Return the answer of a change of the assessments of the concept: its state, the total
        row of the table, and the grade of the student in the section """
        return { 'state': self.state(concept), 'total': self.total(),
            'grade': self.student_grade() }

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

class SectionStudentController:
    """ The routes of the page of a student of a section (main.py), which check that the logged
    user is the professor of the section and the user its student (StudentReview.find()) """

    @staticmethod
    def show(section_id: int, user_id: int):
        """ Show the page of the student, and log the visit with the id of the student """
        review = StudentReview.find(section_id, user_id)
        log_event('visit', { 'review_user_id': review.student.id }, course=review.course.name,
            section_code=review.section_code)
        concepts = EditableConcepts(review)
        return flask.render_template('section_student.html', it={
            'user': flask.session.get('user'),
            'title': review.student_name(),
            'breadcrumbs': [
                { 'href': flask.url_for('get_index', _anchor='taught_courses'),
                    'text': review.course.name },
                # The table of the concepts of the section, or of its activities without them
                { 'href': review.back_url('concepts' if concepts.has_concepts()
                    else 'activities'), 'text': review.section_code },
                { 'href': flask.url_for('get_section_student', section_id=section_id,
                    user_id=user_id), 'text': review.student.username },
            ],
            'review': review,
            # The table of the concepts, which the Concepts tab of the course page shows too
            'concepts': concepts.table(),
            'grade': concepts.student_grade(),
        })

    @staticmethod
    def show_scale(section_id: int):
        """ Answer how to assess the concepts of the students of the section, an HTML fragment for
        the side panel of the pages of its students, only for its professor: the levels that they
        type, with their points, the dimensions, with their weights, the one of the dimension
        parameter marked, and the minutes without changes that close an assessment, from the
        assessment scheme of the section """
        section = SectionController.own_section(section_id)
        scale = section.assessment_scheme.scale()
        dimension = flask.request.args.get('dimension')
        return flask.render_template('assessment_scale.html', it={
            'scale': scale,
            # The weight of each dimension in the achievement of a concept, as a percentage
            'weights': { dimension: f'{round(100 * weight, 1):g}'
                for dimension, weight in scale.weights().items() },
            'dimension': dimension if dimension in DIMENSIONS else None,
        })

    @staticmethod
    def save(section_id: int, user_id: int, concept_code: str):
        """ Change the fields of the JSON body in the open assessment of the concept, or in a new
        one if the concept has none, and answer its state, or 409 with it if its last assessment
        closed, or 400 if the fields are not valid """
        concepts = EditableConcepts(StudentReview.find(section_id, user_id))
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
        concepts = EditableConcepts(StudentReview.find(section_id, user_id))
        concept = concepts.concept(concept_code)
        latest = concepts.record(concept.code).latest()
        if latest is None or not latest.is_open(concepts.scale):
            assessment = concepts.start(concept)
            db.session.commit()
            concepts.log(assessment, [], True)
        return concepts.answer(concept)
