""" The grades of the assessment tasks of the components of tasks of the assessment scheme of a
section (#229, courses/assessment_scheme.py): a score from 0 to 100 for each task of each student,
with notes for the student, which the professor of the section types in the Others tab of the page
of the student (courses/section_student.py), and the student reads in the Others tab of the course
page (courses/student_tasks.py). The grade of a component is the average of the best tasks that
count of each student, a task without score counting 0 (best_tasks()). A scheme with a name may be
used by sections of several courses, so a grade has the course and the code of its section. See
"Assessment schemes" in design/readme.adoc """
import datetime
import math

from courses.assessment_scheme import MAX_TASKS
from courses.concept_assessment import MAX_NOTES_LENGTH, now
from db import db

# Highest score of a task, a percentage, and the decimals that it keeps
MAX_SCORE = 100
SCORE_DECIMALS = 2
# Fields of the grade of a task that the professor changes
TASK_FIELDS = ('score', 'student_notes')

class TaskGrade(db.Model):
    """ The grade of a task of a component of tasks for a student of a section: its score, empty
    while the professor has only written notes, and the notes for the student """
    __tablename__ = 'task_grades'
    __table_args__ = (
        # Its columns are too many for a name of the convention, which PostgreSQL would cut
        db.UniqueConstraint('component_id', 'user_id', 'course', 'section_code', 'task_number',
            name='task_grades_task_key'),
        db.CheckConstraint(f'task_number BETWEEN 1 AND {MAX_TASKS}',
            name='task_grades_task_number_check'),
        db.CheckConstraint(f'score BETWEEN 0 AND {MAX_SCORE}', name='task_grades_score_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # The component of the task. Deleting it (its scheme, its course) deletes its grades, but the
    # form of the scheme keeps the components that have grades (AssessmentForm)
    component_id = db.Column(db.Integer,
        db.ForeignKey('assessment_components.id', ondelete='CASCADE'), nullable=False)
    # The student, and the course and code of their section, as their other grades (Progress),
    # so a student who repeats the course starts again. Deleting the user deletes their grades
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    course = db.Column(db.String(64), nullable=False)
    section_code = db.Column(db.String(10), nullable=False)
    # The task of the component, from 1 to its task_count
    task_number = db.Column(db.SmallInteger, nullable=False)
    # Its score, a percentage with SCORE_DECIMALS, or None while it has only notes
    score = db.Column(db.Float)
    # Notes for the student, who reads them in the course page
    student_notes = db.Column(db.String(MAX_NOTES_LENGTH), nullable=False, default='')
    # The professor who changed it last (None after their user is deleted), and when
    grader_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'))
    updated = db.Column(db.DateTime(timezone=True), nullable=False)

    @staticmethod
    def of_users(component_ids: list, course: str, section_code: str, user_ids: list) -> dict:
        """ Return the grades of the tasks of the given components for the given users in the
        section of the given course and code, as {user id: {component id: {task number:
        TaskGrade}}} """
        if not component_ids or not user_ids:
            return {}
        rows = db.session.scalars(db.select(TaskGrade).where(
            TaskGrade.component_id.in_(component_ids), TaskGrade.course == course,
            TaskGrade.section_code == section_code, TaskGrade.user_id.in_(user_ids))).all()
        grades = {}
        for row in rows:
            grades.setdefault(row.user_id, {}).setdefault(row.component_id, {})[
                row.task_number] = row
        return grades

    @staticmethod
    def graded_tasks(component_ids: list) -> dict:
        """ Return the highest number of the tasks of each of the given components that have a
        score or notes for some student of some section, as {component id: number}, without the
        components that have none """
        if not component_ids:
            return {}
        rows = db.session.execute(db.select(TaskGrade.component_id,
            db.func.max(TaskGrade.task_number)).where(
            TaskGrade.component_id.in_(component_ids), TaskGrade.graded())
            .group_by(TaskGrade.component_id)).all()
        return dict(rows)

    @staticmethod
    def graded_sections(component_ids: list) -> dict:
        """ Return the sections whose students have a score or notes in some task of the given
        components, and which of them, as {(course, section code): {component id}} """
        if not component_ids:
            return {}
        rows = db.session.execute(db.select(TaskGrade.course, TaskGrade.section_code,
            TaskGrade.component_id).where(TaskGrade.component_id.in_(component_ids),
            TaskGrade.graded()).distinct()).all()
        sections = {}
        for course, code, component_id in rows:
            sections.setdefault((course, code), set()).add(component_id)
        return sections

    @staticmethod
    def graded():
        """ Return the condition of the grades that the professor wrote: a score or notes """
        return db.or_(TaskGrade.score.is_not(None), TaskGrade.student_notes != '')

    def change(self, fields: dict, grader_id: int) -> list:
        """ Change the grade to the given fields (check_task_fields()), by the professor of the
        given id. Return the names of the fields that changed """
        changed = [field for field, value in fields.items() if getattr(self, field) != value]
        for field in changed:
            setattr(self, field, fields[field])
        if changed:
            self.grader_id = grader_id
            self.updated = now()
        return changed

    def view(self) -> dict:
        """ Return the grade for the pages: its score, its notes for the student, and the time of
        its last change, which the pages show in the time zone of the browser, or in UTC without
        scripts """
        updated = self.updated.astimezone(datetime.timezone.utc)
        return { 'score': self.score, 'student_notes': self.student_notes,
            'time': self.updated.isoformat(), 'utc': updated.strftime('%Y-%m-%d %H:%M UTC') }

def check_task_fields(body) -> dict:
    """ Return the fields of the grade of a task in the JSON body of a request (unchecked), an
    object with some of TASK_FIELDS: the score, a number from 0 to MAX_SCORE rounded to
    SCORE_DECIMALS, or None to clear it, and the notes for the student, a text of up to
    MAX_NOTES_LENGTH characters. Raise ValueError if it is not such an object, or it has none """
    if not isinstance(body, dict) or not body or not set(body) <= set(TASK_FIELDS):
        raise ValueError('not fields of the grade of a task')
    fields = dict(body)
    score = fields.get('score')
    if 'score' in fields and score is not None:
        if (not isinstance(score, (int, float)) or isinstance(score, bool)
                or not math.isfinite(score) or not 0 <= score <= MAX_SCORE):
            raise ValueError('invalid score')
        fields['score'] = round(float(score), SCORE_DECIMALS)
    notes = fields.get('student_notes', '')
    # PostgreSQL does not keep the NUL character in texts
    if not isinstance(notes, str) or len(notes) > MAX_NOTES_LENGTH or '\0' in notes:
        raise ValueError('invalid student_notes')
    return fields

def best_tasks(scores: dict, task_count: int, counted: int | None) -> tuple:
    """ Return the grade of a component of task_count tasks from the scores of its tasks
    ({number: score or None}): the average of its best counted tasks (all of them without
    counted), a task without score counting 0, and the numbers of the tasks that do not count, as
    (grade, {number}). Between equal scores, the earlier tasks count, as in
    static/js/section/progress-table.js. The grade of a component without tasks is None """
    if task_count <= 0:
        return None, set()
    keep = min(counted or task_count, task_count)
    # sorted() is stable, so the earlier ones of equal scores stay first
    ranked = sorted(range(1, task_count + 1), key=lambda number: -(scores.get(number) or 0))
    return sum(scores.get(number) or 0 for number in ranked[:keep]) / keep, set(ranked[keep:])
