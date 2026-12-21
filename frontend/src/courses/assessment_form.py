""" The form of the assessment scheme of a section (#229), in the Assessment tab of the settings of
its page (section.html): its components in a table, a row each, the two of the catalog first
(activities and concepts, whose numbers of tasks come from the version of the course of the
section) and the components of assessment tasks that the professor adds below them, with their
weights, which sum 100, and the scale of the assessments of the concepts
(courses/assessment_scheme.py). The rows of the table are the entries of a FieldList, in their
order; the kind of each one comes from its position, never from the request. The changes keep the
grades of the tasks (courses/task_grade.py): a component with grades is not removed, nor loses its
graded tasks, nor counts fewer of its best ones (check_graded()). SectionController applies it
(POST /section/<id>/assessment) """

import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from sqlalchemy import or_
from wtforms import validators

from courses.assessment_scheme import (CATALOG_KINDS, DIMENSION_FIELDS, LEVEL_FIELDS,
    MAX_COMPONENTS, MAX_DESCRIPTION_LENGTH, MAX_LEVEL_POINTS, MAX_LOCK_MINUTES, MAX_NAME_LENGTH,
    MAX_TASKS, MIN_LOCK_MINUTES, RUBRIC_FIELDS, TASKS, TOTAL_WEIGHT)
from courses.concept_assessment import DIMENSIONS, ConceptAssessment
from courses.course_controller import CourseController
from courses.course_section import CourseSection, section_code
from courses.task_grade import TaskGrade

def strip(text: str | None) -> str | None:
    """ Return the text without spaces at its ends, the filter of the texts of the form """
    return text.strip() if isinstance(text, str) else text

def scale_field(label, maximum: int, minimum: int = 0) -> wtforms.IntegerField:
    """ Return an integer field of the scale of the concepts: optional, since the form leaves out
    the scale while the concepts weigh nothing, and AssessmentForm.check_scale() requires it
    otherwise """
    return wtforms.IntegerField(label,
        validators=[validators.Optional(), validators.NumberRange(minimum, maximum)])

class ComponentForm(wtforms.Form):
    """ A row of the table of the components of a scheme. The components of the catalog take only
    their weight and description; the ones of tasks also their name, their number of tasks, and
    how many of them count. component_id tells which component of tasks of the scheme the row is,
    or nothing for a new one """
    component_id = wtforms.IntegerField(widget=wtforms.widgets.HiddenInput(),
        validators=[validators.Optional()])
    task_count = wtforms.IntegerField(lazy_gettext('Tasks'),
        validators=[validators.Optional(), validators.NumberRange(0, MAX_TASKS)])
    counted = wtforms.IntegerField(lazy_gettext('Counted'),
        validators=[validators.Optional(), validators.NumberRange(1, MAX_TASKS)])
    name = wtforms.StringField(lazy_gettext('Component'), filters=[strip],
        validators=[validators.Length(max=MAX_NAME_LENGTH)])
    description = wtforms.TextAreaField(lazy_gettext('Description'), filters=[strip],
        validators=[validators.Length(max=MAX_DESCRIPTION_LENGTH)])
    weight = wtforms.IntegerField(lazy_gettext('Weight'),
        validators=[validators.InputRequired(), validators.NumberRange(0, TOTAL_WEIGHT)])

class AssessmentForm(flask_wtf.FlaskForm):
    """ The assessment scheme of a section that its professor changes: its components and the
    scale of the concepts (SCALE_FIELDS). A request with more rows than MAX_COMPONENTS keeps the
    first ones """
    components = wtforms.FieldList(wtforms.FormField(ComponentForm),
        min_entries=len(CATALOG_KINDS), max_entries=MAX_COMPONENTS)
    explains_weight = scale_field(lazy_gettext('Explains'), TOTAL_WEIGHT)
    applies_weight = scale_field(lazy_gettext('Applies'), TOTAL_WEIGHT)
    transfers_weight = scale_field(lazy_gettext('Transfers'), TOTAL_WEIGHT)
    level0_points = scale_field(lazy_gettext('Level %(level)d', level=0), MAX_LEVEL_POINTS)
    level1_points = scale_field(lazy_gettext('Level %(level)d', level=1), MAX_LEVEL_POINTS)
    level2_points = scale_field(lazy_gettext('Level %(level)d', level=2), MAX_LEVEL_POINTS)
    level3_points = scale_field(lazy_gettext('Level %(level)d', level=3), MAX_LEVEL_POINTS)
    lock_minutes = scale_field(lazy_gettext('Minutes that close an assessment'),
        MAX_LOCK_MINUTES, MIN_LOCK_MINUTES)
    apply = wtforms.SubmitField(lazy_gettext('Apply'))

    def __init__(self, *args, counts: dict, rubric_locked: bool, graded: dict, **kwargs):
        """ The form of a scheme, with the number of tasks of each component of the catalog in the
        version of the course of the section ({kind: count}, None if it cannot be loaded), whether
        the rubric of the concepts (the weights of the dimensions and the points of the levels) is
        locked, since the section has assessments with levels: its fields are read only and keep
        the values of the scheme, whatever a request sends, and the components of tasks with
        grades (graded_components()) """
        super().__init__(*args, **kwargs)
        self.counts = counts
        self.rubric_locked = rubric_locked
        self.graded = graded
        if rubric_locked:
            for name in RUBRIC_FIELDS:
                field = getattr(self, name)
                field.data, field.raw_data, field.process_errors = field.object_data, [], []
                field.render_kw = { **(field.render_kw or {}), 'readonly': True }

    def blank_row(self) -> ComponentForm:
        """ Return an empty row of a component of tasks, whose fields have __index__ in place of
        the position, which the page writes when it adds the row to the table """
        return ComponentForm(formdata=None, prefix=f'{self.components.name}-__index__-')

    def kinds(self) -> list:
        """ Return the kind of each row, by its position: the components of the catalog first """
        return [CATALOG_KINDS[index] if index < len(CATALOG_KINDS) else TASKS
            for index in range(len(self.components.entries))]

    def concepts_shown(self) -> bool:
        """ Return whether the course has concepts, so the form shows their scale """
        return bool(self.counts.get('concepts'))

    def concepts_weigh(self) -> bool:
        """ Return whether the scale of the concepts counts: the course has concepts, and the row
        of the concepts weighs more than 0 (a valid weight, or else the scale is checked too) """
        weight = self.components.entries[1].form.weight.data
        return self.concepts_shown() and (not isinstance(weight, int) or weight > 0)

    def validate(self, extra_validators=None) -> bool:
        """ Check the fields, and the rules between them (check_components() and check_scale()).
        Errors of the whole table go to form_errors """
        valid = super().validate(extra_validators)
        # Every check runs, so the page shows all the errors at once
        components, scale = self.check_components(), self.check_scale()
        return valid and components and scale

    def check_components(self) -> bool:
        """ Check the rows: a component of tasks has a name, not the one of another component, and
        a number of tasks; it counts at most its tasks; a component without tasks weighs nothing;
        and the weights sum TOTAL_WEIGHT. Errors go to the field, and the one of the sum to
        form_errors. Only the fields without errors are compared """
        rows = [entry.form for entry in self.components.entries]
        names = { gettext('Activities').casefold(), gettext('Concepts').casefold() }
        for row, kind in zip(rows, self.kinds()):
            count = self.counts.get(kind) if kind != TASKS else row.task_count.data
            if kind == TASKS:
                self.check_task_row(row, names)
            if count == 0 and not row.weight.errors and row.weight.data:
                row.weight.errors.append(gettext('A component without assessment tasks must weigh'
                    ' nothing.'))
        self.check_graded(rows)
        weights = [row.weight for row in rows]
        if (not any(field.errors for field in weights)
                and sum(field.data for field in weights) != TOTAL_WEIGHT):
            self.form_errors.append(gettext('The weights of the components must sum %(total)d%%.',
                total=TOTAL_WEIGHT))
        return not self.form_errors and not any(row.errors for row in rows)

    @staticmethod
    def check_task_row(row: ComponentForm, names: set) -> None:
        """ Check the rules of a row of a component of tasks, adding the casefolded name of the
        component to the names of the components before it, which it must not repeat """
        if not row.name.errors:
            if not row.name.data:
                row.name.errors.append(gettext('Write the name of the component.'))
            elif row.name.data.casefold() in names:
                row.name.errors.append(gettext('Another component has this name.'))
            else:
                names.add(row.name.data.casefold())
        if row.task_count.data is None and not row.task_count.errors:
            row.task_count.errors.append(gettext('Write the number of assessment tasks.'))
        elif (row.counted.data is not None and not row.counted.errors
                and not row.task_count.errors and row.counted.data > row.task_count.data):
            row.counted.errors.append(gettext('Count at most the tasks of the component.'))

    def check_graded(self, rows: list) -> None:
        """ Check that the rows keep the grades of the tasks of the components that have them: the
        row of each one stays, with at least the number of its last graded task, and with as many
        tasks that count, if only its best ones counted or count now (a change of all of them to
        all of them is a change of the number of tasks). Errors go to the field, and the ones of
        the removed components to form_errors """
        kept = set()
        for row, kind in zip(rows, self.kinds()):
            component_id = row.component_id.data if kind == TASKS else None
            if component_id not in self.graded or component_id in kept:
                continue
            kept.add(component_id)
            component, number = self.graded[component_id]
            if row.task_count.errors or row.task_count.data is None:
                continue
            if row.task_count.data < number:
                row.task_count.errors.append(gettext('Task %(number)d has grades: the component'
                    ' needs at least %(number)d tasks.', number=number))
            elif not row.counted.errors:
                before = best_counted(component.counted, component.task_count)
                after = best_counted(row.counted.data, row.task_count.data)
                if ((before or after) and (after or row.task_count.data)
                        < (before or component.task_count)):
                    row.counted.errors.append(gettext('The tasks of the component have grades:'
                        ' at least %(counted)d of them must count.',
                        counted=before or component.task_count))
        for component_id, (component, _) in self.graded.items():
            if component_id not in kept:
                self.form_errors.append(gettext('The component %(name)s has grades: it cannot be'
                    ' removed.', name=component.name))

    def check_scale(self) -> bool:
        """ Check the scale of the concepts when it counts (concepts_weigh()): its fields are
        required, the weights of the dimensions sum TOTAL_WEIGHT, and the points of the levels
        never go down, with more than 0 in the top one. A locked rubric keeps the values of the
        scheme, so only its lock minutes are checked. Errors go to the last field of their group,
        or to the level whose points go down """
        if not self.concepts_weigh():
            return True
        names = ('lock_minutes',) if self.rubric_locked else (*RUBRIC_FIELDS, 'lock_minutes')
        for name in names:
            field = getattr(self, name)
            if field.data is None and not field.errors:
                field.errors.append(gettext('This field is required.'))
        if self.rubric_locked:
            return not self.lock_minutes.errors
        dimensions = [getattr(self, name) for name in DIMENSION_FIELDS]
        if (not any(field.errors for field in dimensions)
                and sum(field.data for field in dimensions) != TOTAL_WEIGHT):
            dimensions[-1].errors.append(gettext('The weights of the dimensions must sum'
                ' %(total)d%%.', total=TOTAL_WEIGHT))
        levels = [getattr(self, name) for name in LEVEL_FIELDS]
        if not any(field.errors for field in levels):
            for lower, higher in zip(levels, levels[1:]):
                if higher.data < lower.data:
                    higher.errors.append(gettext('A level must not have fewer points than the'
                        ' level before it.'))
            # Points that never go down are all 0 when the top level has 0
            if not any(field.errors for field in levels) and levels[-1].data <= 0:
                levels[-1].errors.append(gettext('The top level must have more than 0 points.'))
        return not any(getattr(self, name).errors for name in names)

    def values(self) -> dict:
        """ Return the values of the valid form for AssessmentScheme.update(): the rows in their
        order, with their kinds, and the fields of the scale that count (none while the concepts
        weigh nothing, and only the lock minutes of a locked rubric) """
        rows = []
        for entry, kind in zip(self.components.entries, self.kinds()):
            row = entry.form
            tasks = kind == TASKS
            rows.append({ 'component_id': row.component_id.data if tasks else None,
                'kind': kind, 'weight': row.weight.data, 'description': row.description.data or '',
                'name': row.name.data if tasks else None,
                'task_count': row.task_count.data if tasks else None,
                'counted': row.counted.data if tasks else None })
        values = { 'components': rows }
        if self.concepts_weigh():
            names = ('lock_minutes',) if self.rubric_locked else (*RUBRIC_FIELDS, 'lock_minutes')
            values.update({ name: getattr(self, name).data for name in names })
        return values

def best_counted(counted: int | None, task_count: int) -> int | None:
    """ Return how many of the best tasks of a component count, or None if all of them count """
    return counted if counted is not None and counted < task_count else None

def course_counts(course) -> dict:
    """ Return the number of assessment tasks of each component of the catalog in the course
    (vyg.Course): its problems and pages that have points, and its concepts that weigh, as
    {kind: count} """
    points = CourseController.material_points(course)
    concepts = course.concept_map.concepts.values() if course.concept_map else []
    return { 'activities': sum(1 for value in points.values() if value > 0),
        'concepts': sum(1 for concept in concepts if concept.weight > 0) }

def catalog_counts(section: CourseSection) -> dict:
    """ Return the number of assessment tasks of each component of the catalog in the version of
    the course of the section (course_counts()), or None for each one if that version cannot be
    loaded """
    course = CourseController.load_course(section.course, section)
    return dict.fromkeys(CATALOG_KINDS) if course is None else course_counts(course)

def rubric_in_use(section: CourseSection) -> bool:
    """ Return whether the section has assessments of concepts with levels, which used the rubric
    of its scheme, so it cannot change anymore """
    return ConceptAssessment.query.filter(ConceptAssessment.course == section.course.name,
        ConceptAssessment.section_code == section_code(section),
        or_(*(getattr(ConceptAssessment, dimension).isnot(None) for dimension in DIMENSIONS))
    ).first() is not None

def graded_components(section: CourseSection) -> dict:
    """ Return the components of tasks of the scheme of the section whose tasks have grades (a
    score or notes), with the number of their last graded task, as {component id: (component,
    number)} """
    components = { component.id: component for component in section.assessment_scheme.components
        if component.kind == TASKS }
    graded = TaskGrade.graded_tasks(list(components), section_code(section))
    return { component_id: (components[component_id], number)
        for component_id, number in graded.items() }

def assessment_form(section: CourseSection, sent: bool = True) -> AssessmentForm:
    """ Return the form of the assessment scheme of the section, with its values, or the ones of
    the request if it was sent (not for the form of the section) """
    return AssessmentForm(**({} if sent else { 'formdata': None }),
        data=section.assessment_scheme.values(), counts=catalog_counts(section),
        rubric_locked=rubric_in_use(section), graded=graded_components(section))
