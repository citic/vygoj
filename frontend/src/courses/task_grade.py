""" The grades of the assessment tasks of the components of tasks of the assessment scheme of a
section (#229, courses/assessment_scheme.py): a score from 0 to 100 for each task of each student,
with notes for the student and for the professor, which the professor of the section types in the
Others tab of the page of the student (courses/section_student.py), and the student reads, without
the notes for the professor, in the Others tab of the course page (courses/student_tasks.py). The
grade of a component is the average of the best tasks that count of each student, a task without
score counting 0 (best_tasks()). A scheme with a name may be used by sections of several courses,
so a grade has the course and the code of its section. See "Assessment schemes" in
design/readme.adoc """
import datetime
import math

from courses.assessment_scheme import MAX_TASKS
from courses.concept_assessment import (MAX_CRITERION_VALUES, MAX_NOTES_LENGTH, NOTE_FIELDS,
    now)
from db import db

# Highest score of a task, a percentage, and the decimals that it keeps
MAX_SCORE = 100
SCORE_DECIMALS = 2
# Fields of the grade of a task that the professor changes: its score, or the values of the
# criteria of its rubric, or the value of its scale, and its notes for the student and for the
# professor, as the ones of the assessments of concepts
VALUE_FIELDS = ('score', 'criteria', 'scale_value')
TASK_FIELDS = (*VALUE_FIELDS, *NOTE_FIELDS)

class TaskGrade(db.Model):
    """ The grade of a task of a component of tasks for a student of a section: its score, empty
    while the professor has only written notes, and the notes for the student and for the
    professor """
    __tablename__ = 'task_grades'
    __table_args__ = (
        # Its columns are too many for a name of the convention, which PostgreSQL would cut
        db.UniqueConstraint('component_id', 'user_id', 'course', 'section_code', 'task_number',
            name='task_grades_task_key'),
        db.CheckConstraint(f'task_number BETWEEN 1 AND {MAX_TASKS}',
            name='task_grades_task_number_check'),
        db.CheckConstraint(f'score BETWEEN 0 AND {MAX_SCORE}', name='task_grades_score_check'),
        # The values of the criteria of a rubric, from 0 to MAX_SCORE as the values of its scales
        # (an element without value is NULL, which the comparisons with ALL let through)
        db.CheckConstraint(f'cardinality(criterion_values) BETWEEN 1 AND {MAX_CRITERION_VALUES}'
            f' AND 0 <= ALL (criterion_values) AND {MAX_SCORE} >= ALL (criterion_values)',
            name='task_grades_criterion_values_check'),
        db.CheckConstraint(f'scale_value BETWEEN 0 AND {MAX_SCORE}',
            name='task_grades_scale_value_check'),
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
    # Its score, a percentage with SCORE_DECIMALS, or None while it has only notes. With a
    # rubric or a scale, the server computes it from their values (Rubric.score(), Scale.score())
    score = db.Column(db.Float)
    # The value of each criterion of the rubric of the component, in their order (None for a
    # criterion without value), or None for a direct grade or a rubric without values. The
    # criteria of a rubric that graded a task never change, so the score stays its grade
    criterion_values = db.Column(db.ARRAY(db.Float))
    # The value of the scale of the component, or None for another breakdown or without value:
    # the value of a level of a discrete scale, or the one that the professor typed in a
    # continuous one. The score is its fraction (Scale.score())
    scale_value = db.Column(db.Float)
    # Notes for the student, who reads them in the course page, and for the professor, which only
    # the professor reads
    student_notes = db.Column(db.String(MAX_NOTES_LENGTH), nullable=False, default='')
    professor_notes = db.Column(db.String(MAX_NOTES_LENGTH), nullable=False, default='')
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
    def last_tasks(component_ids: list, course: str, section_code: str) -> dict:
        """ Return the highest number of the tasks of each of the given components that have a
        score or notes in the section of the given course and code, as graded_tasks() """
        rows = db.session.execute(db.select(TaskGrade.component_id,
            db.func.max(TaskGrade.task_number)).where(
            TaskGrade.component_id.in_(component_ids), TaskGrade.course == course,
            TaskGrade.section_code == section_code, TaskGrade.graded())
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
        return db.or_(TaskGrade.score.is_not(None), TaskGrade.student_notes != '',
            TaskGrade.professor_notes != '')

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

    def view(self, notes: tuple) -> dict:
        """ Return the grade for the pages: its score, the given notes (the ones for the student
        in the course page, and for the professor too in their pages), and the time of its last
        change, which the pages show in the time zone of the browser, or in UTC without scripts """
        updated = self.updated.astimezone(datetime.timezone.utc)
        return { 'score': self.score, **{ field: getattr(self, field) for field in notes },
            'time': self.updated.isoformat(), 'utc': updated.strftime('%Y-%m-%d %H:%M UTC') }

def check_task_fields(body) -> dict:
    """ Return the fields of the grade of a task in the JSON body of a request (unchecked), an
    object with some of TASK_FIELDS: the score, a number from 0 to MAX_SCORE rounded to
    SCORE_DECIMALS, or None to clear it, the values of the criteria of a rubric (criteria, a list
    of at most MAX_CRITERION_VALUES numbers or None) or the value of a scale (scale_value, a
    number or None), which component_fields() checks with the rubric or the scale, and the notes
    for the student and for the professor, texts of up to MAX_NOTES_LENGTH characters. Raise
    ValueError if it is not such an object, or it has none """
    if not isinstance(body, dict) or not body or not set(body) <= set(TASK_FIELDS):
        raise ValueError('not fields of the grade of a task')
    fields = dict(body)
    criteria = fields.get('criteria', [])
    if not isinstance(criteria, list) or len(criteria) > MAX_CRITERION_VALUES:
        raise ValueError('invalid criteria')
    score = fields.get('score')
    if 'score' in fields and score is not None:
        if (not isinstance(score, (int, float)) or isinstance(score, bool)
                or not math.isfinite(score) or not 0 <= score <= MAX_SCORE):
            raise ValueError('invalid score')
        fields['score'] = round(float(score), SCORE_DECIMALS)
    for field in NOTE_FIELDS:
        notes = fields.get(field, '')
        # PostgreSQL does not keep the NUL character in texts
        if not isinstance(notes, str) or len(notes) > MAX_NOTES_LENGTH or '\0' in notes:
            raise ValueError(f'invalid {field}')
    return fields

def component_fields(component, fields: dict) -> dict:
    """ Return the fields of a change of the grade of a task of the component (check_task_fields())
    to store: a score for a direct grade, or else the values of the criteria of its rubric, each
    one checked by its scale (Rubric.check_values()), None if none has a value, or the value of
    its scale (Scale.check_value()), and the score that they give (Rubric.score(),
    Scale.score()). Raise ValueError for the fields of another breakdown: a score of a task with a
    rubric or a scale, values of criteria without a rubric, or a value without a scale """
    fields = dict(fields)
    rubric, scale = component.rubric, component.scale
    # The field of the values that the breakdown of the component takes
    taken = 'criteria' if rubric else 'scale_value' if scale else 'score'
    if any(field in fields for field in VALUE_FIELDS if field != taken):
        raise ValueError('fields of another breakdown')
    if 'scale_value' in fields:
        value = fields['scale_value']
        fields['scale_value'] = None if value is None else scale.check_value(value)
        fields['score'] = scale.score(fields['scale_value'])
    if 'criteria' in fields:
        values = rubric.check_values(fields.pop('criteria'))
        fields['criterion_values'] = values if any(value is not None for value in values) \
            else None
        fields['score'] = rubric.score(values)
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
