""" The components of tasks of the assessment scheme of a section with the grades of a student in
their tasks (#229, courses/task_grade.py), read only: a table for each component, with its name,
description, weight, and grade, and a row for each task, with its score, its notes for the student,
and the time of its last change; the tasks that do not count, outside the best ones of the
student, are marked (dropped). The Others tab of the course page shows them to the student, and the
page of the student for the professor of their section edits them (EditableTasks of
courses/section_student.py). They also give the grade of each component, which the grade of the
student in the section weighs (StudentConcepts.grade()). See "Assessment schemes" in
design/readme.adoc """
from courses.assessment_scheme import TASKS
from courses.concept_assessment import grade_view
from courses.material_points import grade_level
from courses.task_grade import TaskGrade, best_tasks

# Decimals of the grades of the components in their tables, as the totals of the concepts
COMPONENT_DECIMALS = 2

def score_view(score: float | None) -> dict:
    """ Return the score of a task for the pages: its text, without needless decimals, and its
    level, whose color they show it in, empty without a score """
    if score is None:
        return { 'text': '', 'level': '' }
    return { 'text': f'{score:g}', 'level': grade_level(score) }

class StudentTasks:
    """ The components of tasks of the scheme of a section with the grades of a student, read
    only """

    def __init__(self, scheme, user_id: int | None, section_code: str):
        """ The components of tasks of the scheme (AssessmentScheme), with the grades of the user
        of the given id in the section of the given code, none without a user """
        self.components = [component for component in scheme.components
            if component.kind == TASKS]
        ids = [component.id for component in self.components if component.id is not None]
        self.grades = TaskGrade.of_users(ids, section_code, [user_id]).get(user_id, {}) \
            if user_id is not None else {}

    def has_tasks(self) -> bool:
        """ Return whether some component of tasks has tasks """
        return any(component.task_count for component in self.components)

    def grades_of(self, component) -> dict:
        """ Return the grades of the tasks of the component, as {task number: TaskGrade} """
        return self.grades.setdefault(component.id, {})

    def component_grade(self, component) -> tuple:
        """ Return the grade of the component (best_tasks()), whether some task has a score, and
        the numbers of the tasks that do not count, as (grade, attempted, {number}) """
        scores = { number: grade.score for number, grade in self.grades_of(component).items() }
        grade, dropped = best_tasks(scores, component.task_count, component.counted)
        return grade, any(score is not None for score in scores.values()), dropped

    def state(self, component) -> dict:
        """ Return the state of the component for the page: its grade, a gray 0 while no task has
        a score, and the numbers of the tasks that do not count, in order """
        grade, attempted, dropped = self.component_grade(component)
        return { 'grade': grade_view(grade, COMPONENT_DECIMALS, attempted),
            'dropped': sorted(dropped) }

    def task_view(self, component, number: int) -> dict:
        """ Return the grade of a task of the component for the page: its number, its score as a
        number and as a view (score_view()), its notes for the student, and the time of its last
        change, None for a task without grade """
        grade = self.grades_of(component).get(number)
        view = grade.view() if grade else { 'score': None, 'student_notes': '', 'time': None,
            'utc': '' }
        return { 'number': number, **view, 'view': score_view(view['score']) }

    def table(self) -> list:
        """ Return the components that have tasks for the page, in the order of the scheme: their
        key, id, name, description, weight, number of tasks, how many count, state, and tasks """
        return [{ 'key': component.key(), 'id': component.id, 'name': component.name,
            'description': component.description, 'weight': component.weight,
            'task_count': component.task_count, 'counted': component.counted,
            'state': self.state(component),
            'tasks': [self.task_view(component, number)
                for number in range(1, component.task_count + 1)] }
            for component in self.components if component.task_count]

    def component_grades(self) -> dict:
        """ Return the grade of each component of tasks and whether some of its tasks has a score,
        by its key, as {key: (grade, attempted)}, for the grade of the student in the section """
        return { component.key(): self.component_grade(component)[:2]
            for component in self.components }
