""" The copies of the assessment schemes, rubrics, and scales that a section shares, for the section
alone, and the grades of its students, which go to the components of the copies. A section that
leaves its teaching team gets them (#255, courses/team_membership.py), and so does one that breaks
down a component of the team in its own way (courses/component_change.py), since only the team
changes the ones that it shared. See "Sections out of the team" and "Components out of the team" in
design/readme.adoc """
import collections.abc

from courses.assessment_scheme import SCHEME, TASKS, TOTAL_WEIGHT, AssessmentScheme
from courses.course_section import CourseSection, section_code
from courses.grade_history import GradeHistory
from courses.rubric import Rubric, Scale
from courses.section_breakdown import SectionScheme
from courses.task_grade import TaskGrade
from db import db

class SchemeCopy:
    """ The copies that a section gets of the items (schemes, rubrics, and scales) that it shares,
    which the section owns. They have no name, since names are unique """

    def __init__(self, section: CourseSection, is_shared: collections.abc.Callable):
        """ Take the section, and the function that tells whether an item is copied. The section
        goes on using the other ones """
        self.section, self.is_shared = section, is_shared
        # The copy of each item, and of each component of the copied schemes
        self.copies, self.components = {}, {}

    def copy_of(self, item):
        """ Return the copy of the item, once each, or the item itself if it is not shared, or None
        without an item """
        if item is None or not self.is_shared(item):
            return item
        if item not in self.copies:
            self.copies[item] = self.make(item)
        return self.copies[item]

    def make(self, item):
        """ Return a new item of the section with the values of the given one """
        return { AssessmentScheme: self.copy_scheme, Rubric: self.copy_rubric,
            Scale: self.copy_scale }[type(item)](item)

    def copy_scheme(self, scheme: AssessmentScheme | SectionScheme) -> AssessmentScheme:
        """ Return the copy of a scheme, also as the section sees it, with the ones of what its
        components use, which are not of a team anymore """
        copy = AssessmentScheme(nested=scheme.nested, owner_section=self.section)
        values = scheme.values()
        copy.update({ **values, 'name': None, 'components': self.copied_rows(scheme.components) })
        self.components.update(zip(scheme.components, copy.components))
        return copy

    def copy_component(self, component) -> AssessmentScheme:
        """ Return a new nested scheme of the section with what is inside a component of the team:
        a copy of the scheme that breaks it down, or else a scheme with only a copy of the component
        of tasks """
        if component.kind == SCHEME:
            return self.copy_scheme(component.breakdown)
        copy = AssessmentScheme(nested=True, owner_section=self.section)
        copy.update({ 'components': [{ **row, 'weight': TOTAL_WEIGHT }
            for row in self.copied_rows([component])] })
        self.components[component] = copy.components[0]
        return copy

    def copied_rows(self, components: list) -> list:
        """ Return the values of new components like the given ones, for AssessmentScheme.update(),
        with the copies of what they use """
        return [{ **component.values(), 'component_id': None, 'in_team': True,
            'breakdown': self.copy_of(component.breakdown),
            'rubric': self.copy_of(component.rubric), 'scale': self.copy_of(component.scale) }
            for component in components]

    def copy_rubric(self, rubric: Rubric) -> Rubric:
        """ Return the copy of a rubric, with the ones of the scales of its criteria """
        copy, values = Rubric(owner_section=self.section), rubric.values()
        copy.update({ **values, 'name': None, 'criteria': [{ **row,
            'scale': self.copy_of(criterion.scale) }
            for row, criterion in zip(values['criteria'], rubric.criteria)] }, locked=False)
        return copy

    def copy_scale(self, scale: Scale) -> Scale:
        """ Return the copy of a scale """
        copy = Scale(owner_section=self.section)
        copy.update({ **scale.values(), 'name': None }, locked=False)
        return copy

    def task_ids(self) -> dict:
        """ Return the ids of the copied components of tasks with the ones of their copies, once
        they are stored, as {id: id of the copy} """
        return { component.id: copy.id for component, copy in self.components.items()
            if component.kind == TASKS }

def move_grades(section: CourseSection, component_ids: dict):
    """ Give the grades of the tasks of the section, and their history, to other components that
    grade them in the same way, {id: id of the other one}, which have no grades of the section """
    if not component_ids:
        return
    for model in (TaskGrade, GradeHistory):
        of_section = (model.course == section.course_name,
            model.section_code == section_code(section))
        # The rows that stayed there after somebody deleted their scores and notes
        db.session.execute(db.delete(model).where(*of_section,
            model.component_id.in_(component_ids.values())))
        db.session.execute(db.update(model).where(*of_section,
            model.component_id.in_(component_ids.keys()))
            .values(component_id=db.case(component_ids, value=model.component_id)),
            execution_options={ 'synchronize_session': False })
