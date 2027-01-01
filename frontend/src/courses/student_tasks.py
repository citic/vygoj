""" The components that the professor added to the assessment scheme of a section with the grades of
a student in their tasks (#229, courses/task_grade.py), read only: for each component of tasks, its
name, description, weight, and grade, and a row for each task, with its score, its notes for the
student, and the time of its last change; the tasks that do not count, outside the best ones of
the student, are marked (dropped). A component graded with a rubric (courses/rubric.py) also has
its criteria and the levels of their scales, with their descriptors, which the student reads, and
each task the value and level of each criterion; one graded with a scale has its levels, and each
task the value and level of the scale. A component of a scheme has its name, description, weight,
and grade, the components of its breakdown weighed by their weights, and the components of its
breakdown inside it, at most MAX_DEPTH levels. The Others tab of the course page
shows them to the student, and the page of the student for the professor of their section edits
them (EditableTasks of courses/section_student.py). They also give the grade of each component,
which the grade of the student in the section weighs (StudentConcepts.grade()). See "Assessment
schemes" in design/readme.adoc """
from courses.assessment_scheme import ADDED_KINDS, MAX_DEPTH, SCHEME, TASKS
from courses.concept_assessment import grade_view
from courses.material_points import grade_level
from courses.rubric import Rubric, Scale
from courses.task_grade import TaskGrade, best_tasks

# Decimals of the grades of the components in their tables, as the totals of the concepts
COMPONENT_DECIMALS = 2

def score_view(score: float | None) -> dict:
    """ Return the score of a task for the pages: its text, without needless decimals, and its
    level, whose color they show it in, empty without a score """
    if score is None:
        return { 'text': '', 'level': '' }
    return { 'text': f'{score:g}', 'level': grade_level(score) }

def value_text(value: float | None) -> str:
    """ Return the text of a value of a criterion or of a level, without needless decimals """
    return '' if value is None else f'{value:g}'

def scale_view(scale: Scale) -> dict:
    """ Return a scale for the pages: its name, description, kind, and levels, with their names,
    values, and descriptors """
    values = scale.shown_values()
    return { 'name': values['name'] or '', 'description': values['description'],
        'kind': scale.kind, 'levels': [{ **level, 'text': value_text(level['value']) }
            for level in values['levels']] }

def rubric_view(rubric: Rubric) -> dict:
    """ Return a rubric for the pages: its name, description, criteria (their names,
    descriptions, weights, and the views and the positions of their scales), and scales """
    scales = rubric.scales()
    views = [scale_view(scale) for scale in scales]
    values = rubric.shown_values()
    return { 'name': values['name'] or '', 'description': values['description'],
        'criteria': [criterion_view(row, scales.index(criterion.scale), views)
            for row, criterion in zip(values['criteria'], rubric.criteria)],
        'scales': views }

def criterion_view(values: dict, position: int, scales: list) -> dict:
    """ Return a criterion of a rubric for the pages from its values (Rubric.shown_values()): its
    name, description, weight, and the position of its scale in the given views of the scales of
    the rubric, with its kind and levels """
    return { 'name': values['name'], 'description': values['description'],
        'weight': values['weight'], 'scale': position, 'kind': scales[position]['kind'],
        'levels': scales[position]['levels'] }

def value_view(scale: Scale, value: float | None) -> dict:
    """ Return a value of the scale for the pages: the value, its text, and the name of its level,
    empty without value """
    return { 'value': value, 'text': value_text(value),
        'level': scale.shown(getattr(scale.level_of(value), 'name', '')) }

def criteria_view(rubric: Rubric, values: list | None) -> list:
    """ Return the values of the criteria of a grade with the rubric for the pages (value_view()),
    empty for a criterion without value """
    values = values or [None] * len(rubric.criteria)
    return [value_view(criterion.scale, value)
        for criterion, value in zip(rubric.criteria, values)]

def added_components(scheme) -> list:
    """ Return the components that the professor added to the scheme, in their order """
    return [component for component in scheme.components if component.kind in ADDED_KINDS]

class StudentTasks:
    """ The components that the professor added to the scheme of a section, and the ones of their
    nested schemes, with the grades of a student, read only """
    # The notes of the grades that the pages show: only the ones for the student, who reads them in
    # the course page; the notes for the professor stay in the server
    NOTES = ('student_notes',)

    def __init__(self, scheme, user_id: int | None, course: str, section_code: str,
            grades: dict = None):
        """ The components of the scheme (AssessmentScheme), with the grades of the user of the
        given id in the section of the given course and code, none without a user: the given ones
        ({component id: {task number: TaskGrade}}), if they were loaded with the ones of other
        students """
        self.components = added_components(scheme)
        self.task_components = scheme.task_components()
        # The component of a scheme of each nested component, by its id: a nested scheme breaks
        # down only one component of a tree
        self.parents = { child.id: component for nested, _ in scheme.walk()
            for component in nested.components if component.kind == SCHEME and component.breakdown
            for child in component.breakdown.components }
        ids = [component.id for component in self.task_components if component.id is not None]
        # The dates of the tasks in the section, which table() takes
        self.dates = {}
        self.grades = grades or {}
        if grades is None and user_id is not None:
            self.grades = TaskGrade.of_users(ids, course, section_code, [user_id]).get(user_id, {})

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
        number and as a view (score_view()), the values of the criteria of its rubric, if any
        (criteria_view()), or the value of its scale (value_view()), its notes of NOTES, and the
        time of its last change, None for a task without grade """
        grade = self.grades_of(component).get(number)
        view = grade.view(self.NOTES) if grade else { 'score': None,
            **{ field: '' for field in self.NOTES }, 'time': None, 'utc': '' }
        if component.rubric is not None:
            view['criteria'] = criteria_view(component.rubric,
                grade.criterion_values if grade else None)
        if component.scale is not None:
            view['scale_value'] = value_view(component.scale, grade.scale_value if grade else None)
        return { 'number': number, **view, 'view': score_view(view['score']) }

    def dates_view(self, component, number: int) -> dict | None:
        """ Return when a task of the component starts and ends for the page (TaskTimes.view()), or
        None if the section does not tell it """
        times = self.dates.get((component.id, number))
        return times and times.view()

    def table(self, has_catalog: bool = True, dates: dict = None) -> list:
        """ Return the components that have tasks for the page, in the order of the scheme, numbered
        after the ones of the catalog, unless the section has no repo, and so no catalog
        (AssessmentComponent.number()), with the given dates of the tasks in the section
        (TaskDates.of_section()) """
        self.dates = dates or {}
        return self.views(self.components, '', 0, has_catalog)

    def views(self, components: list, prefix: str, depth: int, has_catalog: bool = True) -> list:
        """ Return the views of the given components that have tasks: their key, id, kind, number
        (their position from 1, after the number of their component of a scheme, e.g. 4.2),
        name, description, weight, and state, and, for a component of tasks, its number of tasks,
        how many count, its rubric or its scale, if any (rubric_view(), scale_view()), and its
        tasks with their dates, or, for a component of a scheme, the name of its breakdown and the
        views of its components """
        views = []
        for component in components:
            if not component.task_total():
                continue
            number = f'{prefix}{component.number(has_catalog)}'
            view = { 'key': component.key(), 'id': component.id, 'kind': component.kind,
                'number': number, 'name': component.name, 'description': component.description,
                'weight': component.weight, 'state': self.state(component) }
            if component.kind == TASKS:
                view.update({ 'task_count': component.task_count, 'counted': component.counted,
                    'rubric': rubric_view(component.rubric) if component.rubric else None,
                    'scale': scale_view(component.scale) if component.scale else None,
                    'tasks': [{ **self.task_view(component, task),
                        'dates': self.dates_view(component, task) }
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
