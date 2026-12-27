""" What the students did in a section, which its deletion would lose (#97): who has work of their
own in it, the progress of each one, for the page that its professor confirms
(courses/section_removal.py), and the deletion of the rows that are kept by the code of the section.
See "Closing a section" in design/readme.adoc """
import dataclasses

from courses.concept_assessment import ConceptAssessment
from courses.course_controller import CourseController
from courses.course_section import CourseSection, Enrollment, section_code
from courses.grade_history import GradeHistory
from courses.section_average import student_grades
from courses.section_invitation import SectionInvitation
from courses.task_grade import TaskGrade
from daily_activity import DailyActivity, LastActivity
from data_table import fold
from db import db
from pages.answer import Answer
from runs import Run
from users import Progress, User

# The tables with what the professor assessed in a section, which never counts in another one
ASSESSED_MODELS = (ConceptAssessment, TaskGrade)
# The ones with what the students did, which may count in the other section that they take at once
SOLVED_MODELS = (Progress, Answer, Run)

def of_section(model, section: CourseSection):
    """ Return the SQL condition of the rows of the section in a table that keeps the name of the
    course and the code of the section """
    return db.and_(model.course == section.course.name,
        model.section_code == section_code(section))

def user_ids_of(model, *conditions) -> set:
    """ Return the ids of the users with a row of the table that meets the SQL conditions """
    return set(db.session.scalars(db.select(model.user_id).where(*conditions).distinct()))

def own_workers(section: CourseSection) -> set:
    """ Return the ids of the users with work of their own in the section: what its professor
    assessed, and what they solved, unless it is also in the other section that they took at once
    (#244). Who only opened the course did no work, and the professor who runs the solutions of the
    students does not count """
    solved = DailyActivity.workers(section)
    # A row without activity in the section, e.g. because it could not be counted, may be the only
    # one of that work, so it is of the section
    uncounted = set().union(*(user_ids_of(model, of_section(model, section))
        for model in SOLVED_MODELS)) - solved
    assessed = set().union(*(user_ids_of(model, of_section(model, section))
        for model in ASSESSED_MODELS))
    return (assessed | uncounted | DailyActivity.own_workers(section)) \
        - { section.course.repo.user_id }

@dataclasses.dataclass(frozen=True)
class StudentWork:
    """ What a student did in the section, a row of the table of the page """
    user_id: int
    name: str
    avatar_guid: str | None
    # Whether they are still a student of the section, whose professor opens their page
    enrolled: bool
    # Their grade in the section (grade_summary()), or None if its course cannot be loaded
    grade: dict | None
    # In how many problems and pages they have a grade
    solved: int
    # When they were active in the section for the last time, or None if they never were
    last_active: LastActivity | None

class SectionWork:
    """ What the deletion of a section would lose, for the page that confirms it """

    def __init__(self, section: CourseSection):
        self.section = section
        # The ids of the users with work of their own, also of the ones who withdrew
        self.worker_ids = own_workers(section)
        self.enrolled = CourseSection.student_counts([section]).get(section.id, 0)
        self.invited = len(SectionInvitation.of_section(section.id))

    def is_empty(self) -> bool:
        """ True if the section may be deleted: nobody has work of their own in it """
        return not self.worker_ids

    def last_active(self) -> LastActivity | None:
        """ Return when any student with work was active in the section for the last time """
        moments = DailyActivity.last_active_students(self.section)
        return LastActivity.of(max((moment for user_id, moment in moments.items()
            if user_id in self.worker_ids), default=None))

    def students(self) -> list:
        """ Return what each student with work did, as StudentWork, sorted by their names """
        users = db.session.scalars(db.select(User).where(User.id.in_(self.worker_ids))).all()
        enrolled = user_ids_of(Enrollment, Enrollment.section_id == self.section.id,
            Enrollment.is_active())
        course = CourseController.load_course(self.section.course, self.section)
        grades = student_grades(self.section, course, [user.id for user in users]) if course else {}
        solved = dict(db.session.execute(db.select(Progress.user_id, db.func.count())
            .where(of_section(Progress, self.section)).group_by(Progress.user_id)).all())
        moments = DailyActivity.last_active_students(self.section)
        rows = [StudentWork(user.id, user.fullname or user.username, user.avatar_guid,
            user.id in enrolled, grades.get(user.id), solved.get(user.id, 0),
            LastActivity.of(moments.get(user.id))) for user in users]
        return sorted(rows, key=lambda row: (fold(row.name), row.user_id))

def delete_work(section: CourseSection):
    """ Delete the rows of a section without own work that are kept by its code, so a new section
    with the same code starts without them, in the transaction of the request. What the users did
    still counts in their activity, out of any course. A run in progress stays, since it stores its
    result when it ends, and the next ones delete it (runs.py) """
    for model, *conditions in ((Progress,), (Answer,), (GradeHistory,),
            (Run, Run.finished.is_not(None))):
        db.session.execute(db.delete(model).where(of_section(model, section), *conditions))
    DailyActivity.forget_section(section)
