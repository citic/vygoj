""" The components that the professor added to the assessment scheme of a section with the grades of
a student in their tasks (#229, courses/task_grade.py), read only: for each component of tasks, its
name, description, weight, and grade, and a row for each task, with its score, its notes for the
student, and the time of its last change; the tasks that do not count, outside the best ones of
the student, are marked (dropped). A component of a scheme has its name, description, weight, and
grade, the components of its breakdown weighed by their weights, and the components of its
breakdown inside it, at most MAX_DEPTH levels. The Others tab of the course page shows them to the
student, and the page of the student for the professor of their section edits them (EditableTasks
of courses/section_student.py). They also give the grade of each component, which the grade of the
student in the section weighs (StudentConcepts.grade()). See "Assessment schemes" in
design/readme.adoc """
from courses.assessment_scheme import ADDED_KINDS, MAX_DEPTH, SCHEME, TASKS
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

def added_components(scheme) -> list:
    """ Return the components that the professor added to the scheme, in their order """
    return [component for component in scheme.components if component.kind in ADDED_KINDS]

class StudentTasks:
    """ The components that the professor added to the scheme of a section, and the ones of their
    nested schemes, with the grades of a student, read only """

    def __init__(self, scheme, user_id: int | None, course: str, section_code: str):
        """ The components of the scheme (AssessmentScheme), with the grades of the user of the
        given id in the section of the given course and code, none without a user """
        self.components = added_components(scheme)
        self.task_components = scheme.task_components()
        # The component of a scheme of each nested component, by its id: a nested scheme breaks
        # down only one component of a tree
        self.parents = { child.id: component for nested, _ in scheme.walk()
            for component in nested.components if component.kind == SCHEME and component.breakdown
            for child in component.breakdown.components }
        ids = [component.id for component in self.task_components if component.id is not None]
        self.grades = TaskGrade.of_users(ids, course, section_code, [user_id]).get(user_id, {}) \
            if user_id is not None else {}

    def has_tasks(self) -> bool:
        """ Return whether some component of tasks has tasks """
        return any(component.task_count for component in self.task_components)

    def grades_of(self, component) -> dict:
        """ Return the grades of the tasks of the component, as {task number: TaskGrade} """
        return self.grades.setdefault(component.id, {})

    def component_grade(self, component, depth: int = 0) -> tuple:
        """ Return the grade of the component, whether some task has a score, and the numbers of
        the tasks that do not count, as (grade, attempted, {number}): the average of the best
        tasks that count of a component of tasks (best_tasks()), or the grades of the components
        of the breakdown of a component of a scheme weighed by their weights, a component without
        tasks counting 0, and None for a component without tasks """
        if component.kind == SCHEME:
            if component.breakdown is None or depth >= MAX_DEPTH:
                return None, False, set()
            parts = [(child.weight, *self.component_grade(child, depth + 1)[:2])
                for child in added_components(component.breakdown)]
            if all(grade is None for _, grade, _ in parts):
                return None, False, set()
            return (sum(weight * (grade or 0) for weight, grade, _ in parts) / 100,
                any(attempted for _, _, attempted in parts), set())
        scores = { number: grade.score for number, grade in self.grades_of(component).items() }
        grade, dropped = best_tasks(scores, component.task_count, component.counted)
        return grade, any(score is not None for score in scores.values()), dropped

    def state(self, component) -> dict:
        """ Return the state of the component for the page: its grade, a gray 0 while no task has
        a score, and the numbers of the tasks that do not count, in order """
        grade, attempted, dropped = self.component_grade(component)
        return { 'grade': grade_view(grade, COMPONENT_DECIMALS, attempted),
            'dropped': sorted(dropped) }

    def ancestors(self, component) -> list:
        """ Return the components of schemes that have the component in their breakdowns, from the
        nearest one, at most MAX_DEPTH """
        found = []
        while component.id in self.parents and len(found) < MAX_DEPTH:
            component = self.parents[component.id]
            found.append(component)
        return found

    def task_view(self, component, number: int) -> dict:
        """ Return the grade of a task of the component for the page: its number, its score as a
        number and as a view (score_view()), its notes for the student, and the time of its last
        change, None for a task without grade """
        grade = self.grades_of(component).get(number)
        view = grade.view() if grade else { 'score': None, 'student_notes': '', 'time': None,
            'utc': '' }
        return { 'number': number, **view, 'view': score_view(view['score']) }

    def table(self) -> list:
        """ Return the components that have tasks for the page, in the order of the scheme """
        return self.views(self.components, '', 0)

    def views(self, components: list, prefix: str, depth: int) -> list:
        """ Return the views of the given components that have tasks: their key, id, kind, number
        (their position from 1, after the number of their component of a scheme, e.g. 4.2),
        name, description, weight, and state, and, for a component of tasks, its number of tasks,
        how many count, and its tasks, or, for a component of a scheme, the name of its breakdown
        and the views of its components """
        views = []
        for component in components:
            if not component.task_total():
                continue
            number = f'{prefix}{component.position + 1}'
            view = { 'key': component.key(), 'id': component.id, 'kind': component.kind,
                'number': number, 'name': component.name, 'description': component.description,
                'weight': component.weight, 'state': self.state(component) }
            if component.kind == TASKS:
                view.update({ 'task_count': component.task_count, 'counted': component.counted,
                    'tasks': [self.task_view(component, task)
                        for task in range(1, component.task_count + 1)] })
            elif depth < MAX_DEPTH:
                view.update({ 'scheme_name': component.breakdown.name,
                    'components': self.views(added_components(component.breakdown),
                        f'{number}.', depth + 1) })
            views.append(view)
        return views

    def component_grades(self) -> dict:
        """ Return the grade of each component that the professor added to the scheme and whether
        some of its tasks has a score, by its key, as {key: (grade, attempted)}, for the grade of
        the student in the section """
        return { component.key(): self.component_grade(component)[:2]
            for component in self.components }
