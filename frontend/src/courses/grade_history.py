""" The history of the grades of the students of the sections (#226): the grade that each student
had at the end of each day when they, or their professor, changed it, in each problem and page of
the course and in each task of the assessment scheme. The other tables keep only the last grade
(Progress of users.py, courses/task_grade.py), and the charts of a student
(profiles/progress_charts.py) show how the one of the section got there. The assessments of the
concepts need no history, since each one is a row with its date (courses/concept_assessment.py).
rebuild() makes the table again from the activity log. See "Grades over time" in
design/readme.adoc """
import datetime
import math
import typing

from sqlalchemy.dialects import postgresql

from courses.assessment_scheme import MAX_TASKS, AssessmentComponent
from courses.course_section import NO_SECTION_CODE
from courses.section_calendar import local_date, today
from courses.task_grade import MAX_SCORE, TaskGrade
from daily_activity import counted_places, event_moment
from db import db, is_id
from users import User

MAX_EVALUATION_LENGTH = 64
# Events of the activity log with the grade of a problem or a page
GRADE_EVENTS = ('run_new', 'run_repeated', 'answer')
# Rows that rebuild() stores in each statement
ROWS_PER_INSERT = 1000

class GradeHistory(db.Model):
    """ The grade of a student in a problem, a page, or a task at the end of a day """
    __tablename__ = 'grade_history'
    __table_args__ = (
        # A row is of a problem or a page, or of a task of a component
        db.CheckConstraint('num_nonnulls(evaluation, component_id) = 1 AND'
            ' num_nonnulls(component_id, task_number) <> 1', name='grade_history_item_check'),
        db.CheckConstraint(f'grade BETWEEN 0 AND {MAX_SCORE}', name='grade_history_grade_check'),
        # One grade per day for each one, which the last change of the day replaces
        db.Index('grade_history_evaluation_key', 'user_id', 'course', 'section_code',
            'evaluation', 'day', unique=True, postgresql_where=db.text('evaluation IS NOT NULL')),
        db.Index('grade_history_task_key', 'component_id', 'user_id', 'course', 'section_code',
            'task_number', 'day', unique=True,
            postgresql_where=db.text('component_id IS NOT NULL')),
    )
    id = db.Column(db.Integer, primary_key=True)
    # The student, the course, and the code of their section, as their grades (Progress). Deleting
    # the user deletes them
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    course = db.Column(db.String(64), nullable=False)
    section_code = db.Column(db.String(10), nullable=False)
    # The name of the problem or page, or the component and the number of the task
    evaluation = db.Column(db.String(MAX_EVALUATION_LENGTH))
    component_id = db.Column(db.Integer,
        db.ForeignKey('assessment_components.id', ondelete='CASCADE'))
    task_number = db.Column(db.SmallInteger)
    # The date in the time zone of the sections (TIME_ZONE)
    day = db.Column(db.Date, nullable=False)
    # From 0 to 100, or None if the professor cleared the score of the task
    grade = db.Column(db.Float)

    @staticmethod
    def record(grade: float | None, **item):
        """ Store the grade of today of the item, the other columns of its row, in the transaction
        of the request, which the caller commits with the grade itself """
        statement = postgresql.insert(GradeHistory).values(day=today(), grade=grade, **item)
        # The columns of the unique index of the kind of item, which is only for its rows
        kind = GradeHistory.evaluation if 'evaluation' in item else GradeHistory.component_id
        db.session.execute(statement.on_conflict_do_update(
            index_elements=[*item, 'day'], index_where=kind.is_not(None),
            set_={ 'grade': statement.excluded.grade }))

    @staticmethod
    def record_task(task: TaskGrade):
        """ Store the score of today of the task, which the caller commits """
        GradeHistory.record(task.score, user_id=task.user_id, course=task.course,
            section_code=task.section_code, component_id=task.component_id,
            task_number=task.task_number)

class TaskScore(typing.NamedTuple):
    """ The score that a task had, as the one of a TaskGrade, for the grades of the components
    (StudentTasks) """
    score: float | None

class StudentHistory:
    """ The history of the grades of a student in a section """

    def __init__(self, rows: list):
        """ Take the rows of GradeHistory, from the first day to the last one """
        self.rows = rows

    @staticmethod
    def of_student(user_id: int, course: str, section_code: str,
            component_ids: list) -> 'StudentHistory':
        """ Return the history of the user in the course, in the section of the given code, with
        the tasks of the given components """
        owner = (GradeHistory.user_id == user_id, GradeHistory.course == course,
            GradeHistory.section_code == section_code)
        rows = [row for condition in (GradeHistory.evaluation.is_not(None),
            GradeHistory.component_id.in_(component_ids))
            for row in db.session.scalars(db.select(GradeHistory).where(*owner, condition))]
        return StudentHistory(sorted(rows, key=lambda row: row.day))

    def first_day(self) -> datetime.date | None:
        """ Return the day of the first grade, or None without grades """
        return self.rows[0].day if self.rows else None

    def until(self, day: datetime.date) -> tuple:
        """ Return the grades that the student had at the end of the day, as the ones of now: the
        ones of the problems and pages, {name: grade} (Progress.load()), and the ones of the
        tasks, {component id: {task number: TaskScore}} (TaskGrade.of_users()) """
        evaluations, tasks = {}, {}
        for row in self.rows:
            if row.day > day:
                break
            if row.evaluation is not None:
                evaluations[row.evaluation] = round(row.grade, 2)
            else:
                tasks.setdefault(row.component_id, {})[row.task_number] = TaskScore(row.grade)
        return evaluations, tasks

# Rebuilding ---------------------------------------------------------------------------------------

def is_grade(value) -> bool:
    """ True if the value of the log, which may be edited by hand, is a grade """
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
        and math.isfinite(value) and 0 <= value <= MAX_SCORE)

def event_grades(event: dict) -> list:
    """ Return the grades of an event of the activity log, as [(course, section code, evaluation,
    component id, task number, grade)]: the one of a problem or a page in the section of the user,
    and in the other one that they take at once if it counts there too, or the one of a task """
    data = event.get('data') or {}
    places = [place for place in counted_places(event) if place[1] not in ('', NO_SECTION_CODE)]
    if event['event'] == 'task_grade':
        component_id, number, score = (data.get(name)
            for name in ('component_id', 'task_number', 'score'))
        valid = (is_id(component_id) and is_id(number) and number <= MAX_TASKS
            and (score is None or is_grade(score)))
        return [(*place[:2], None, component_id, number, score) for place in places[:1] if valid]
    name = event.get('material')
    if (event['event'] not in GRADE_EVENTS or not isinstance(name, str)
            or not 0 < len(name) <= MAX_EVALUATION_LENGTH):
        return []
    # The other section may have other questions in the page, so it has a grade of its own
    grades = (data.get('grade'), data.get('shared_grade', data.get('grade')))
    return [(course, code, name, None, None, grades[shared])
        for course, code, shared in places if is_grade(grades[shared])]

def move_items(users: dict, event: dict):
    """ Give the grades of the tasks of a section, {user: {item: grade}} of rebuild(), to the
    components that took them when it left its teaching team or returned to it
    (courses/team_membership.py), which the event of its new assessment tells """
    pairs = (event.get('data') or {}).get('moved_components')
    if not isinstance(pairs, list):
        return
    moved = { pair[0]: pair[1] for pair in pairs
        if isinstance(pair, list) and len(pair) == 2 and all(map(is_id, pair)) }
    place = (event['course'], event['section_code'])
    for user, grades in users.items():
        users[user] = { (*item[:3], moved.get(item[3], item[3]), *item[4:])
            if item[:2] == place else item: grade for item, grade in grades.items() }

def rebuild(events) -> int:
    """ Replace the history of the grades with the one of the events of the activity log
    (activity_log.read_events()), and return the number of rows. The deleted users are left out,
    also the ones whose username was given to another user later, the deleted components, and the
    grades of a section before its deletion, whose code another one may have later """
    users = {}
    for event in events:
        if event['event'] == 'user_delete':
            users.pop((event.get('data') or {}).get('username'), None)
            continue
        if event['event'] == 'section_delete':
            place = (event['course'], event['section_code'])
            users = { user: { item: grade for item, grade in grades.items()
                if item[:2] != place } for user, grades in users.items() }
            continue
        if event['event'] == 'assessment_apply':
            move_items(users, event)
        found, moment = event_grades(event), event_moment(event)
        if not found or not moment:
            continue
        # The professor grades the tasks, and the event has the id of the student
        user = event['user'] if event['event'] != 'task_grade' \
            else event['data'].get('assessed_user_id')
        if isinstance(user, (str, int)):
            users.setdefault(user, {}).update({ (*item, local_date(moment)): grade
                for *item, grade in found })
    user_ids = dict(db.session.execute(db.select(User.username, User.id)).all())
    # The ids of the users of the tasks are keys as their usernames
    user_ids.update({ user_id: user_id for user_id in user_ids.values() })
    component_ids = { None, *db.session.scalars(db.select(AssessmentComponent.id)) }
    names = ('course', 'section_code', 'evaluation', 'component_id', 'task_number', 'day')
    rows = [{ 'user_id': user_ids[user], **dict(zip(names, item)), 'grade': grade }
        for user, grades in users.items() if user in user_ids
        for item, grade in grades.items() if item[3] in component_ids]
    # The grades that the servers store from here wait until the end
    db.session.execute(db.text('LOCK TABLE grade_history IN SHARE ROW EXCLUSIVE MODE'))
    db.session.execute(db.delete(GradeHistory))
    for start in range(0, len(rows), ROWS_PER_INSERT):
        db.session.execute(db.insert(GradeHistory), rows[start:start + ROWS_PER_INSERT])
    db.session.commit()
    return len(rows)
