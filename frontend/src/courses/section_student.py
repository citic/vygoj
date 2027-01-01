""" The page of a student of a section for its professor (#228). Its Exercises tab has the contents
of the course as the student sees them in the course page, with their dates and the grades of the
student, read only, whose links open the reviews of the student (#234,
templates/contents_macros.html). Its Concepts tab has the concepts of the concept map of the version
of the course that the section shows, in the tree of their topics, with the assessments of the
student, which the professor records there with dynamic assessment (courses/concept_assessment.py).
Only the professor of the course opens the page, for the students of the section
(StudentReview.find()), and every change saves itself: a value or a note changes the open assessment
of its concept, or opens the first one, and [+] opens a new one after the last one closed. Its table
is the one of the Concepts tab of the course page (courses/student_concepts.py), with fields, and
the notes for the professor. Its Others tab has the components of tasks of the assessment scheme of
the section (#229), whose scores and notes for the student the professor types there, and which save
themselves too (EditableTasks, courses/task_grade.py). The concepts that the course takes from the
courses that it requires show in the side panel how the student did in them there (#239,
courses/requisite_assessments.py). Its Profile tab has who the student is, their activity
(profiles/student_profile.py), and the charts of their progress (profiles/progress_charts.py). The
page also shows the grade of the student in the section (courses/section_grade.py). See "Assessment
of concepts", "Assessment schemes", "Page of a user", and "Progress of a student" in
design/readme.adoc """
import flask
from flask_babel import get_locale, gettext

from activity_log import log_event
from courses.concept_assessment import NOTE_FIELDS, ConceptAssessment, check_fields
from courses.concept_map import Concept
from courses.contents_view import contents_view
from courses.course_controller import CourseController
from courses.course_grade import store_grades
from courses.course_section import CourseSection, section_code
from courses.grade_history import GradeHistory
from courses.material_points import weights_of
from courses.requisite_assessments import RequisiteAssessments
from courses.rubric import concepts_rubric
from courses.section_breakdown import section_scheme
from courses.section_controller import SectionController
from courses.student_concepts import StudentConcepts
from courses.student_review import StudentReview
from courses.student_tasks import StudentTasks, rubric_view
from courses.task_dates import TaskDates
from courses.task_grade import TaskGrade, check_task_fields, component_fields, now
from db import db
from profiles.progress_charts import SectionGrades, progress_charts
from profiles.student_profile import student_profile
from users import User

class EditableConcepts(StudentConcepts):
    """ The concepts of the course of a student of a section, with their assessments, which the
    professor of the section changes, with every note """

    NOTES = NOTE_FIELDS

    def __init__(self, review: StudentReview):
        """ The concepts of the student of the review, in the version of the course of their
        section, assessed with the rubric of the concepts of the scheme of the section """
        self.scheme = section_scheme(review.section)
        super().__init__(review.course, review.student.id, review.section_code,
            concepts_rubric(self.scheme))
        self.review = review
        self.requisites = RequisiteAssessments(review)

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
        seconds_left = latest.seconds_left(self.scheme.lock_minutes) if latest is not None else 0
        is_open = seconds_left > 0
        return { **super().state(concept),
            'editable': latest is None or is_open,
            'can_open': latest is not None and not is_open,
            'closes_in': round(seconds_left, 1) if is_open else None }

    def requisites_url(self, code: str) -> str | None:
        """ Return the URL of the assessments of the student in the concept of the given code in the
        courses that this one requires, for the side panel, or None if there are none """
        return self.requisites.url(code)

    def student_grade(self, tasks: StudentTasks = None) -> dict:
        """ Return the grade of the student in the section, which the page shows below their name,
        as the card of the course in the home page shows it to them (StudentConcepts.grade()),
        weighed by the assessment scheme of the section, with the given grades of its components
        of tasks, or else the ones of the database """
        review = self.review
        tasks = tasks or StudentTasks(self.scheme, review.student.id, review.course.name,
            review.section_code)
        return self.grade(review.grades,
            weights_of(CourseController.material_values(review.course)),
            self.scheme.component_weights(), self.scheme.component_names(),
            tasks.component_grades())

    def answer(self, concept: Concept) -> dict:
        """ Return the answer of a change of the assessments of the concept: its state, the total
        row of the table, the grade of the student in the section, and the prerequisites to review
        before every concept that fails, as HTML, since a change of a concept also changes the
        suggestions of the ones that depend on it """
        return { 'state': self.state(concept), 'total': self.total(),
            'grade': self.student_grade(),
            'suggestions': flask.render_template('concept_suggestions.html',
                it={ 'suggestions': self.suggestions() }) }

    def log(self, assessment: ConceptAssessment, changed: list, new: bool):
        """ Log the change of the assessment, with the student, the concept, whether the
        assessment is new, the values of the criteria after the change, and which notes changed,
        never their text """
        log_event('concept_assess', { 'assessed_user_id': self.review.student.id,
            'concept': assessment.concept_code, 'assessment_id': assessment.id, 'new': new,
            'criteria': assessment.criterion_values,
            'notes': [field for field in changed if field.endswith('_notes')] },
            course=self.review.course.name, section_code=self.review.section_code)

    def start(self, concept: Concept) -> ConceptAssessment:
        """ Return a new empty assessment of the concept, in its record and in the session """
        assessment = ConceptAssessment.start(self.review.student.id, self.review.course.name,
            self.review.section_code, concept.code)
        self.record(concept.code).assessments.append(assessment)
        return assessment

class EditableTasks(StudentTasks):
    """ The components of tasks of the scheme of the section of a student, and of its nested
    schemes, with their grades, which the professor of the section changes, also their notes for
    the professor """
    NOTES = NOTE_FIELDS

    def __init__(self, review: StudentReview):
        """ The components of the scheme of the section of the student of the review, with their
        grades """
        super().__init__(section_scheme(review.section), review.student.id,
            review.course.name, review.section_code)
        self.review = review

    def component(self, component_id: int):
        """ Return the component of tasks of the given id, or stop the request with 404 if the
        tree of the scheme does not have it, or it has no tasks """
        component = next((component for component in self.task_components
            if component.id == component_id and component.task_count), None)
        if component is None:
            flask.abort(404)
        return component

    def task_grade(self, component, number: int) -> TaskGrade:
        """ Return the grade of the task of the given number of the component, a new one in the
        session if it has none, or stop the request with 404 if the component does not have the
        task """
        if not 1 <= number <= component.task_count:
            flask.abort(404)
        grade = self.grades_of(component).get(number)
        if grade is None:
            review = self.review
            grade = TaskGrade(component_id=component.id, user_id=review.student.id,
                course=review.course.name, section_code=review.section_code, task_number=number,
                student_notes='', professor_notes='', updated=now())
            db.session.add(grade)
            self.grades_of(component)[number] = grade
        return grade

    def answer(self, component, number: int) -> dict:
        """ Return the answer of a change of the grade of a task of the component: the grade of
        the task, the state of the component and of the components of schemes that have it in
        their breakdowns, by their ids, and the grade of the student in the section """
        return { 'task': self.task_view(component, number),
            'components': { str(item.id): self.state(item)
                for item in (component, *self.ancestors(component)) },
            'grade': EditableConcepts(self.review).student_grade(self) }

    def log(self, grade: TaskGrade, changed: list):
        """ Log the change of the grade of the task, with the student, the component, the task,
        its score after the change, the values of the criteria of its rubric or the value of its
        scale, if any, and which notes changed, never their text """
        values = {}
        if grade.criterion_values is not None or 'criterion_values' in changed:
            values['criteria'] = grade.criterion_values
        if grade.scale_value is not None or 'scale_value' in changed:
            values['scale_value'] = grade.scale_value
        log_event('task_grade', { 'assessed_user_id': self.review.student.id,
            'component_id': grade.component_id, 'task_number': grade.task_number,
            'score': grade.score, **values,
            'notes': [field for field in changed if field.endswith('_notes')] },
            course=self.review.course.name, section_code=self.review.section_code)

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
        tasks = EditableTasks(review)
        return flask.render_template('section_student.html', it={
            'user': flask.session.get('user'),
            'title': review.student_name(),
            'breadcrumbs': [
                { 'href': flask.url_for('get_index', _anchor='taught_courses'),
                    'text': review.course.name },
                # The script of the page makes it open the tab that the page shows
                { 'href': review.back_url(), 'text': review.section_code },
                { 'href': review.page_url(), 'text': review.student.username },
            ],
            'review': review,
            # The table of the contents as the student sees it, for the Exercises tab, with the
            # links of the professor of the section, who extends the deadlines there
            **contents_view(review.dates(), review.section, review.grades, hide_drafts=True),
            'edits_deadlines': True,
            'chosen': review.section,
            # The table of the concepts, which the Concepts tab of the course page shows too
            'concepts': concepts.table(),
            # The components of tasks of the scheme of the section with the grades of the student,
            # for the Others tab, or None if it has none with tasks
            'tasks': (tasks.table(review.section.course is not None,
                TaskDates.of_section(review.section.id)) if tasks.has_tasks() else None),
            'grade': concepts.student_grade(tasks),
            'profile': student_profile(review.section, review.student),
            'progress_charts': progress_charts(review.section, review.student.id, SectionGrades(
                review.section, concepts, tasks, review.grades,
                weights_of(CourseController.material_values(review.course)))),
        })

    @staticmethod
    def show_scale(section_id: int):
        """ Answer how to assess the concepts of the students of the section, an HTML fragment for
        the side panel of the pages of its students, only for its professor: the rubric of the
        concepts of the assessment scheme of the section, with its criteria, the one of the
        criterion parameter (its position, from 0) marked, and the levels of their scales, and
        the minutes without changes that close an assessment """
        scheme = SectionController.own_section(section_id).assessment_scheme
        return flask.render_template('assessment_scale.html', it={
            'rubric': rubric_view(concepts_rubric(scheme)),
            'lock_minutes': scheme.lock_minutes,
            'criterion': flask.request.args.get('criterion', type=int),
        })

    @staticmethod
    def show_requisites(section_id: int, user_id: int, concept_code: str):
        """ Answer how the student did in the concept of the given code in the courses that the one
        of the section requires (requisite_assessments.py), an HTML fragment for the side panel of
        the page of the student, and log who looked at it, or 404 if the course does not take the
        concept from another one """
        review = StudentReview.find(section_id, user_id)
        requisites = RequisiteAssessments(review)
        concept_map = requisites.concept_map
        if concept_code not in concept_map.assessed_in:
            flask.abort(404)
        sections = requisites.view(concept_code)
        log_event('concept_lookup', { 'assessed_user_id': review.student.id,
            'concept': concept_code, 'sections': [{ 'course': item['section'].course_name,
                'section_code': section_code(item['section']) } for item in sections] },
            course=review.course.name, section_code=review.section_code)
        return flask.render_template('concept_requisites.html', it={
            'concept': concept_map.name(concept_code, str(get_locale())),
            'student_name': review.student_name(),
            'sections': sections,
        })

    @staticmethod
    def save(section_id: int, user_id: int, concept_code: str):
        """ Change the fields of the JSON body in the open assessment of the concept, or in a new
        one if the concept has none, and answer its state, or 409 with it if its last assessment
        closed, or 400 if the fields are not valid """
        # A coordinator may be giving another scheme, with another rubric, to the section
        CourseSection.lock(section_id, shared=True)
        concepts = EditableConcepts(StudentReview.find(section_id, user_id))
        concept = concepts.concept(concept_code)
        try:
            fields = check_fields(flask.request.get_json(silent=True), concepts.rubric)
        except ValueError:
            return { 'error': gettext('The values of the assessment are not valid.') }, 400
        assessment = concepts.record(concept.code).latest()
        new = assessment is None
        if new:
            assessment = concepts.start(concept)
        elif not assessment.is_open(concepts.scheme.lock_minutes):
            return { **concepts.answer(concept), 'error': gettext('The last assessment of this '
                'concept closed: press + to start a new one.') }, 409
        changed = assessment.change(fields)
        if not (changed or new):
            return concepts.answer(concept)
        db.session.commit()
        store_grades(section_id, [user_id])
        concepts.log(assessment, changed, new)
        return concepts.answer(concept)

    @staticmethod
    def save_task(section_id: int, user_id: int, component_id: int, number: int):
        """ Change the fields of the JSON body (the score, or the values of the criteria of the
        rubric of the component or the value of its scale, and the notes) in the grade of the task
        of the given number of the component of tasks of the given id, and answer its state, or
        400 if the fields are not valid. A change that changes nothing is not stored nor logged """
        # A coordinator may be giving another scheme to the section, whose old components would be
        # deleted with this grade
        CourseSection.lock(section_id, shared=True)
        tasks = EditableTasks(StudentReview.find(section_id, user_id))
        component = tasks.component(component_id)
        try:
            fields = component_fields(component,
                check_task_fields(flask.request.get_json(silent=True)))
        except ValueError:
            return { 'error': gettext('The values of the grade are not valid.') }, 400
        grade = tasks.task_grade(component, number)
        new = grade.id is None
        changed = grade.change(fields, User.logged_id())
        if changed:
            if 'score' in changed:
                GradeHistory.record_task(grade)
            db.session.commit()
            if 'score' in changed:
                store_grades(section_id, [user_id])
            tasks.log(grade, changed)
        elif new:
            # An empty grade is not stored
            db.session.expunge(grade)
            del tasks.grades_of(component)[number]
        return tasks.answer(component, number)

    @staticmethod
    def open_new(section_id: int, user_id: int, concept_code: str):
        """ Open a new empty assessment of the concept, unless its last one is still open, and
        answer its state """
        CourseSection.lock(section_id, shared=True)
        concepts = EditableConcepts(StudentReview.find(section_id, user_id))
        concept = concepts.concept(concept_code)
        latest = concepts.record(concept.code).latest()
        if latest is None or not latest.is_open(concepts.scheme.lock_minutes):
            assessment = concepts.start(concept)
            db.session.commit()
            concepts.log(assessment, [], True)
        return concepts.answer(concept)
