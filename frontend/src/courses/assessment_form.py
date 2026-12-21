""" The form of the assessment scheme of a section (#229), in the Assessment tab of its page
(section.html): a fieldset for the scheme of the section and one for each nested scheme
of its tree (courses/scheme_tree.py), which one Apply changes at once, so every scheme and the tree
stay valid. The scheme of the section has its name, its description, and its components in a
table, a row each, the two of the catalog first (activities and concepts, whose numbers of tasks
come from the version of the course of the section), and the components that the professor adds
below them, with their weights, which sum 100, and the scale of the assessments of the concepts
(courses/assessment_scheme.py). A nested scheme has the same fields, without the catalog nor the
scale. The breakdown of each added component is a score for each task (a component of tasks,
its direct grade), a scale of levels or a rubric for each task (a component of tasks too,
courses/rubric_form.py, whose rubrics and scales follow the schemes in the form), or a nested
scheme (a component of a scheme), chosen among the nested schemes of the tree, the ones with a
name of the courses of the professor, and the new ones of the form.

Each scheme of the form has a ref: s and its id, or n and a number for a new one (n0, a copy of
the scheme of the section). Only the schemes that the section owns are editable: the page shows
the others read only, with Copy, which makes an editable copy, a new scheme of the section. The
rows of a table are the entries of a FieldList, in their order; the kind of each one comes from
its position and its breakdown, never from the request. The changes keep the grades of the tasks
(courses/task_grade.py) of every section that uses the schemes: a component with grades is not
removed, nor changes its breakdown (its scale or rubric too), nor loses its graded tasks, nor
counts fewer of its best ones, and its scheme stays in the tree of those sections
(check_grades()). SectionController applies it (POST /section/<id>/assessment) """

import re

import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from sqlalchemy import or_
from wtforms import validators

from courses.assessment_scheme import (ADDED_KINDS, CATALOG_KINDS, DIMENSION_FIELDS,
    LEVEL_FIELDS, MAX_BREAKDOWNS, MAX_COMPONENTS, MAX_DEPTH, MAX_DESCRIPTION_LENGTH,
    MAX_LEVEL_POINTS, MAX_LOCK_MINUTES, MAX_NAME_LENGTH, MAX_TASKS, MIN_LOCK_MINUTES,
    RUBRIC_FIELDS, SCALE_FIELDS, SCHEME, TASKS, TOTAL_WEIGHT, AssessmentScheme)
from courses.concept_assessment import DIMENSIONS, ConceptAssessment
from courses.course_controller import CourseController
from courses.course_section import CourseSection, section_code
from courses.rubric import Rubric, Scale
from courses.rubric_form import (MAX_RUBRICS, MAX_SCALES, RubricFieldsets,
    RubricForm, RubricItems, ScaleForm, rubric_data, rubric_key, scale_data, scale_key)
from courses.scheme_tree import (SchemeGraph, available_schemes, choosable_trees, lost_grades,
    name_taken, section_label, sections_using)
from courses.task_grade import TaskGrade
from db import db
from forms import none_if_empty, strip

# The ref of a scheme in the form: s and the id of a stored scheme, or n and a number for a new
# one, which the page gives; NEW_ROOT is a copy of the scheme of the section
REF = re.compile(r'(?P<kind>[sn])(?P<number>[0-9]{1,9})')
NEW_ROOT = 'n0'
# A breakdown of a component: the ref of a scheme, or of a rubric or a scale (RUBRIC_REF and
# SCALE_REF of courses/rubric_form.py)
BREAKDOWN_PATTERN = re.compile(r'^(?:[sn]|rn?|ln?)[0-9]{1,9}$')
# Fields of the form of the scheme of a section, which a nested scheme does not have but its name,
# description, and components
ROOT_FIELDS = ('ref', 'name', 'description', 'components', *SCALE_FIELDS)

def ref_field() -> wtforms.HiddenField:
    """ Return the hidden field of the ref of a scheme """
    return wtforms.HiddenField(filters=[strip], validators=[validators.Optional(),
        validators.Regexp(f'^{REF.pattern}$')])

def scheme_name_field() -> wtforms.StringField:
    """ Return the field of the name of a scheme, optional """
    return wtforms.StringField(lazy_gettext('Name of the scheme'), filters=[strip, none_if_empty],
        validators=[validators.Length(max=MAX_NAME_LENGTH)])

def scheme_description_field() -> wtforms.TextAreaField:
    """ Return the field of the description of a scheme """
    return wtforms.TextAreaField(lazy_gettext('Description of the scheme'), filters=[strip],
        validators=[validators.Length(max=MAX_DESCRIPTION_LENGTH)])

def scale_field(label, maximum: int, minimum: int = 0) -> wtforms.IntegerField:
    """ Return an integer field of the scale of the concepts: optional, since the form leaves out
    the scale while the concepts weigh nothing, and AssessmentForm.check_scale() requires it
    otherwise """
    return wtforms.IntegerField(label,
        validators=[validators.Optional(), validators.NumberRange(minimum, maximum)])

def parse_ref(ref: str | None):
    """ Return the key of the scheme of a ref in SchemeGraph: the id of a stored scheme, or the
    ref of a new one, or None for no ref """
    match = REF.fullmatch(ref or '')
    if match is None:
        return None
    return int(match['number']) if match['kind'] == 's' else ref

class ComponentForm(wtforms.Form):
    """ A row of the table of the components of a scheme. The components of the catalog take only
    their weight and description; the other ones also their name, and their breakdown: none (a
    score for each task) or the ref of a scale or of a rubric for a component of tasks, with their
    number of tasks and how many of them count, or the ref of a scheme. component_id tells which
    component of the scheme the row is, or nothing for a new one """
    component_id = wtforms.IntegerField(widget=wtforms.widgets.HiddenInput(),
        validators=[validators.Optional()])
    task_count = wtforms.IntegerField(lazy_gettext('Tasks'),
        validators=[validators.Optional(), validators.NumberRange(0, MAX_TASKS)])
    counted = wtforms.IntegerField(lazy_gettext('Counted'),
        validators=[validators.Optional(), validators.NumberRange(1, MAX_TASKS)])
    name = wtforms.StringField(lazy_gettext('Component'), filters=[strip],
        validators=[validators.Length(max=MAX_NAME_LENGTH)])
    breakdown = wtforms.StringField(lazy_gettext('Breakdown'), filters=[strip],
        validators=[validators.Optional(), validators.Regexp(BREAKDOWN_PATTERN,
            message=lazy_gettext('Choose a breakdown of the list.'))])
    description = wtforms.TextAreaField(lazy_gettext('Description'), filters=[strip],
        validators=[validators.Length(max=MAX_DESCRIPTION_LENGTH)])
    weight = wtforms.IntegerField(lazy_gettext('Weight'),
        validators=[validators.InputRequired(), validators.NumberRange(0, TOTAL_WEIGHT)])

class BreakdownForm(wtforms.Form):
    """ A nested scheme: its ref, name, description, and components, at least one """
    ref = ref_field()
    name = scheme_name_field()
    description = scheme_description_field()
    components = wtforms.FieldList(wtforms.FormField(ComponentForm), min_entries=1,
        max_entries=MAX_COMPONENTS)

class SchemeEntry:
    """ A scheme of the form: its fields (the AssessmentForm, for the scheme of the section, or a
    BreakdownForm), its key in SchemeGraph, the stored scheme that it changes (None for a new
    one), and whether it is nested """

    def __init__(self, fields, key, stored: AssessmentScheme | None, nested: bool):
        self.fields = fields
        self.key = key
        self.stored = stored
        self.nested = nested

    def rows(self) -> list:
        """ Return the rows of the components of the scheme, ComponentForm """
        return [entry.form for entry in self.fields.components.entries]

    def kinds(self) -> list:
        """ Return the kind of each row: by its position, the components of the catalog first in
        the scheme of a section, and else by its breakdown, a scheme or else tasks """
        catalog = () if self.nested else CATALOG_KINDS
        return [catalog[index] if index < len(catalog) else SCHEME
            if parse_ref(row.breakdown.data) is not None else TASKS
            for index, row in enumerate(self.rows())]

    def component_ids(self) -> list:
        """ Return the component_id of each row that keeps a component of the stored scheme
        (each one once, in the rows of the kinds that the professor adds), or else None """
        ids = { component.id for component in self.stored.components
            if component.kind in ADDED_KINDS } if self.stored else set()
        kept = []
        for row, kind in zip(self.rows(), self.kinds()):
            component_id = row.component_id.data if kind in ADDED_KINDS else None
            kept.append(component_id if component_id in ids else None)
            ids.discard(component_id)
        return kept

    def keep_unsent_breakdowns(self) -> None:
        """ Give each row whose breakdown was not sent (a breakdown with grades, disabled in the
        page) the breakdown of its stored component, found by its id (its nested scheme or its
        rubric), or else the score of each task: WTForms would keep the one of the object data,
        which FieldList pairs with the rows by their order, so a row added above it would shift
        them """
        stored = { component.id: component for component in self.stored.components } \
            if self.stored else {}
        for row, component_id in zip(self.rows(), self.component_ids()):
            if row.breakdown.raw_data == []:
                row.breakdown.data = breakdown_ref(stored.get(component_id))

    def graph_rows(self) -> list:
        """ Return the rows of the scheme for SchemeGraph """
        return [{ 'component_id': component_id, 'kind': kind, 'name': row.name.data,
            'task_count': row.task_count.data if kind == TASKS else None,
            'breakdown': parse_ref(row.breakdown.data) if kind == SCHEME else None }
            for row, kind, component_id in zip(self.rows(), self.kinds(), self.component_ids())]

    def values(self, schemes: dict, items: tuple) -> dict:
        """ Return the values of the valid scheme for AssessmentScheme.update(), with the scheme of
        the breakdown of each component of a scheme, taken from the given schemes ({key:
        AssessmentScheme}) or else stored, and the rubric or the scale of each component of tasks
        that has one, taken from the given rubrics and scales of the form (({key: Rubric}, {key:
        Scale})) or else stored """
        rows = []
        for row, kind, component_id in zip(self.rows(), self.kinds(), self.component_ids()):
            added = kind in ADDED_KINDS
            key = parse_ref(row.breakdown.data) if kind == SCHEME else None
            rows.append({ 'component_id': component_id, 'kind': kind, 'weight': row.weight.data,
                'description': row.description.data or '',
                'name': row.name.data if added else None,
                'task_count': row.task_count.data if kind == TASKS else None,
                'counted': row.counted.data if kind == TASKS else None,
                'breakdown': (schemes.get(key) or db.session.get(AssessmentScheme, key))
                    if key is not None else None,
                'rubric': component_item(row, kind, Rubric, items[0]),
                'scale': component_item(row, kind, Scale, items[1]) })
        return { 'name': self.fields.name.data, 'description': self.fields.description.data or '',
            'components': rows }

class AssessmentForm(flask_wtf.FlaskForm):
    """ The schemes of the tree of the scheme of a section that its professor changes: the scheme
    of the section (its name, description, components, and the scale of the concepts,
    SCALE_FIELDS) and its nested schemes (breakdowns). A request with more rows than
    MAX_COMPONENTS, or more schemes than MAX_BREAKDOWNS, keeps the first ones """
    ref = ref_field()
    name = scheme_name_field()
    description = scheme_description_field()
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
    # The scheme of another section that the page shows (its id), whose nested schemes a copy may
    # keep
    shown = wtforms.IntegerField(widget=wtforms.widgets.HiddenInput(),
        validators=[validators.Optional()])
    breakdowns = wtforms.FieldList(wtforms.FormField(BreakdownForm), max_entries=MAX_BREAKDOWNS)
    # The rubrics and the scales of levels that the section changes or makes
    # (courses/rubric_form.py)
    rubrics = wtforms.FieldList(wtforms.FormField(RubricForm), max_entries=MAX_RUBRICS)
    scales = wtforms.FieldList(wtforms.FormField(ScaleForm), max_entries=MAX_SCALES)
    apply = wtforms.SubmitField(lazy_gettext('Apply'))

    # What the form knows of the section and of the user takes more arguments than the limit
    # pylint: disable-next=too-many-arguments
    def __init__(self, *args, section: CourseSection, shown: AssessmentScheme, user_id: int,
            counts: dict, rubric_locked: bool, sent: bool, **kwargs):
        """ The form of the schemes of the section, showing the tree of the given scheme (the one
        of the section, or another one that the professor may choose, read only), for the
        professor of the given id, with the number of tasks of each component of the catalog in
        the version of the course of the section ({kind: count}, None if it cannot be loaded),
        whether the rubric of the concepts (the weights of the dimensions and the points of the
        levels) is locked, since a section that uses the scheme has assessments with levels: its
        fields are read only and keep the values of the scheme, whatever a request sends, and
        whether the request sent it """
        super().__init__(*args, **kwargs)
        self.section = section
        self.shown_scheme = shown
        self.user_id = user_id
        self.counts = counts
        self.rubric_locked = rubric_locked
        data = kwargs.get('data', {})
        if sent:
            # A read-only scheme of the section is not sent: it keeps its values
            self.root_editable = bool(self.ref.raw_data
                or self.components.entries[0].form.weight.raw_data)
            if not self.root_editable:
                for name in ROOT_FIELDS:
                    getattr(self, name).process(None, data.get(name))
        else:
            self.root_editable = (shown is section.assessment_scheme
                and shown.owner_section_id == section.id)
        if rubric_locked:
            for name in RUBRIC_FIELDS:
                field = getattr(self, name)
                field.data, field.raw_data, field.process_errors = field.object_data, [], []
                field.render_kw = { **(field.render_kw or {}), 'readonly': True }
        self.entries = None
        self.graph = None
        self.lost = []
        self.choosable = None
        self.rubric_items = RubricItems(self)

    # Rows and schemes ---------------------------------------------------------------------------

    def root_entry(self) -> SchemeEntry:
        """ Return the scheme of the section in the form, as it was sent or as the page shows it """
        stored = self.shown_scheme
        ref = self.ref.data or (f's{stored.id}' if stored.id else NEW_ROOT)
        return SchemeEntry(self, parse_ref(ref), stored if ref != NEW_ROOT else None, False)

    def blank_row(self) -> ComponentForm:
        """ Return an empty row of a component of tasks, whose fields have __index__ in place of
        the position, which the page writes when it adds the row to the table """
        return ComponentForm(formdata=None, prefix=f'{self.components.name}-__index__-')

    def blank_breakdown(self) -> BreakdownForm:
        """ Return an empty nested scheme, whose fields have __scheme__ in place of its position
        in the form, which the page writes when it adds the scheme """
        return BreakdownForm(formdata=None, prefix=f'{self.breakdowns.name}-__scheme__-')

    def kinds(self) -> list:
        """ Return the kind of each row of the scheme of the section """
        return self.root_entry().kinds()

    def concepts_shown(self) -> bool:
        """ Return whether the course has concepts, so the form shows their scale """
        return bool(self.counts.get('concepts'))

    def concepts_weigh(self) -> bool:
        """ Return whether the scale of the concepts counts: the course has concepts, and the row
        of the concepts weighs more than 0 (a valid weight, or else the scale is checked too) """
        weight = self.components.entries[1].form.weight.data
        return self.concepts_shown() and (not isinstance(weight, int) or weight > 0)

    # Checks -------------------------------------------------------------------------------------

    def validate(self, extra_validators=None) -> bool:
        """ Check the fields, and the rules between them: the refs of the schemes and their names
        (check_schemes()), the rubrics and the scales of levels (RubricItems.check()), the rows of
        each scheme (check_components()), the scale of the concepts (check_scale()), the tree and
        the grades (check_tree()). Errors of a whole table go to the form_errors of its scheme,
        and the ones of the tree to the ones of the form """
        extra_validators = extra_validators or {}
        if self.root_editable:
            valid = super().validate(extra_validators)
        else:
            # The fields of the scheme of the section were not sent. Every field is validated,
            # so the page shows all the errors at once
            results = [field.validate(self, extra_validators.get(name, ()))
                for name, field in self._fields.items() if name not in ROOT_FIELDS]
            valid = all(results)
        # Every check runs, so the page shows all the errors at once
        schemes = self.check_schemes()
        rubrics = self.rubric_items.check()
        checks = [self.check_components(entry) for entry in self.entries]
        scale = self.check_scale() if self.root_editable else True
        tree = valid and schemes and all(checks) and self.check_tree()
        return valid and schemes and rubrics and all(checks) and scale and tree

    def check_schemes(self) -> bool:
        """ Find the schemes of the form (entries): the scheme of the section, if it is editable,
        and its nested schemes, each one a new one or a scheme of this section, once, with a name
        that no other scheme has. Errors go to form_errors and to the names """
        self.entries = []
        errors = []
        if self.root_editable:
            root = self.root_entry()
            if root.stored is not None and (root.key != self.section.assessment_scheme_id
                    or root.stored.owner_section_id != self.section.id):
                errors.append(gettext('Copy the scheme of another section to change it.'))
            self.entries.append(root)
        for breakdown in self.breakdowns.entries:
            fields = breakdown.form
            key = parse_ref(fields.ref.data)
            stored = db.session.get(AssessmentScheme, key) if isinstance(key, int) else None
            if not changeable_breakdown(key, stored, self.section):
                errors.append(gettext('Copy the scheme of another section to change it.'))
            elif any(entry.key == key for entry in self.entries):
                errors.append(gettext('The form has a scheme twice.'))
            else:
                self.entries.append(SchemeEntry(fields, key, stored, True))
        self.form_errors += sorted(set(errors), key=errors.index)
        for entry in self.entries:
            entry.keep_unsent_breakdowns()
        self.check_names()
        return not errors and not any(entry.fields.name.errors for entry in self.entries)

    def check_names(self) -> None:
        """ Check that no other scheme has the name of each scheme of the form, without regard to
        case """
        names = set()
        for entry in self.entries:
            field = entry.fields.name
            if field.errors or not field.data:
                continue
            if field.data.casefold() in names or name_taken(field.data,
                    entry.stored.id if entry.stored else None):
                field.errors.append(gettext('Another assessment scheme has this name.'))
            names.add(field.data.casefold())

    def check_components(self, entry: SchemeEntry) -> bool:
        """ Check the rows of a scheme: a component that the professor added has a name, not the
        one of another component; a component of tasks has a number of tasks, and counts at most
        them; the breakdown of a component of a scheme is a scheme that the form may choose; a
        component without tasks weighs nothing (the components of schemes are checked with the
        tree); and the weights sum TOTAL_WEIGHT. Errors go to the field, and the one of the sum to
        form_errors. Only the fields without errors are compared """
        rows, form = entry.rows(), entry.fields
        names = { gettext('Activities').casefold(), gettext('Concepts').casefold() }
        for row, kind in zip(rows, entry.kinds()):
            if kind in ADDED_KINDS:
                self.check_added_row(row, kind, names, entry)
            count = self.counts.get(kind) if kind in CATALOG_KINDS else row.task_count.data
            if kind != SCHEME and count == 0 and not row.weight.errors and row.weight.data:
                row.weight.errors.append(gettext('A component without assessment tasks must weigh'
                    ' nothing.'))
        weights = [row.weight for row in rows]
        if (not any(field.errors for field in weights)
                and sum(field.data for field in weights) != TOTAL_WEIGHT):
            form.form_errors.append(gettext('The weights of the components must sum %(total)d%%.',
                total=TOTAL_WEIGHT))
        return not form.form_errors and not any(row.errors for row in rows)

    def check_added_row(self, row: ComponentForm, kind: str, names: set,
            entry: SchemeEntry) -> None:
        """ Check the rules of a row of a component that the professor added, adding the casefolded
        name of the component to the names of the components before it, which it must not
        repeat """
        if not row.name.errors:
            if not row.name.data:
                row.name.errors.append(gettext('Write the name of the component.'))
            elif row.name.data.casefold() in names:
                row.name.errors.append(gettext('Another component has this name.'))
            else:
                names.add(row.name.data.casefold())
        if kind == SCHEME:
            if not row.breakdown.errors:
                key = parse_ref(row.breakdown.data)
                if key == entry.key:
                    row.breakdown.errors.append(gettext('A scheme cannot break down a component'
                        ' of itself.'))
                elif not self.may_choose(key):
                    row.breakdown.errors.append(gettext('Choose a breakdown of the list.'))
            return
        items = self.rubric_items
        if row.breakdown.data and not row.breakdown.errors and not (
                items.may_choose_rubric(rubric_key(row.breakdown.data))
                or items.may_choose_scale(scale_key(row.breakdown.data))):
            row.breakdown.errors.append(gettext('Choose a breakdown of the list.'))
        if row.task_count.data is None and not row.task_count.errors:
            row.task_count.errors.append(gettext('Write the number of assessment tasks.'))
        elif (row.counted.data is not None and not row.counted.errors
                and not row.task_count.errors and row.counted.data > row.task_count.data):
            row.counted.errors.append(gettext('Count at most the tasks of the component.'))

    def may_choose(self, key) -> bool:
        """ Return whether a component may be broken down by the scheme of the key: a nested
        scheme of the form, or a stored nested one of the tree of the scheme of the section or of
        the scheme that the page showed, or one with a name of the courses of the professor """
        if not isinstance(key, int):
            return key != NEW_ROOT and any(entry.key == key for entry in self.entries)
        return key in self.choosable_ids()

    def choosable_ids(self) -> set:
        """ Return the ids of the stored nested schemes that a component may choose (may_choose()),
        read once """
        if self.choosable is None:
            shown = db.session.get(AssessmentScheme, self.shown.data) \
                if isinstance(self.shown.data, int) else self.shown_scheme
            self.choosable = { scheme.id
                for tree in choosable_trees(self.section, shown, self.user_id)
                for scheme, depth in tree.walk() if depth > 0 }
            self.choosable |= { scheme.id
                for scheme in available_schemes(self.user_id, nested=True) }
        return self.choosable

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

    def root_key(self):
        """ Return the key of the scheme of the section after the change """
        return self.entries[0].key if self.root_editable else self.section.assessment_scheme_id

    def check_tree(self) -> bool:
        """ Check the schemes as the change would leave them (SchemeGraph): the tree of the
        scheme of the section and of each nested scheme of the form (no scheme inside itself, nor
        too deep), the components of schemes without tasks, which weigh nothing, and the grades of
        the tasks (check_grades()) """
        self.graph = SchemeGraph({ entry.key: entry.graph_rows() for entry in self.entries })
        errors = [self.graph.check(self.root_key(), nested=False)]
        errors += [self.graph.check(entry.key, nested=True) for entry in self.entries
            if entry.nested]
        errors = [error for error in errors if error]
        self.form_errors += sorted(set(errors), key=errors.index)
        if errors:
            return False
        for entry in self.entries:
            for row, kind in zip(entry.rows(), entry.kinds()):
                if (kind == SCHEME and row.weight.data
                        and not self.graph.task_total(parse_ref(row.breakdown.data))):
                    row.weight.errors.append(gettext('A component without assessment tasks must'
                        ' weigh nothing.'))
        return self.check_grades() and not any(row.errors for entry in self.entries
            for row in entry.rows())

    def check_grades(self) -> bool:
        """ Check that the change keeps the grades of the tasks of every section that uses its
        schemes: the row of each component with grades stays a component of tasks, with at least
        the number of its last graded task, and with as many tasks that count, if only its best
        ones counted or count now (a change of all of them to all of them is a change of the
        number of tasks), and it stays in the tree of each section with its grades
        (lost_grades()). Errors go to the field, and the ones of the components that leave a tree
        to form_errors """
        stored = [entry.stored for entry in self.entries if entry.stored is not None]
        components = { component.id: component for scheme in stored
            for component in scheme.components if component.kind == TASKS }
        graded = TaskGrade.graded_tasks(list(components))
        reported = set()
        for entry in self.entries:
            for row, kind, component_id in zip(entry.rows(), entry.kinds(),
                    entry.component_ids()):
                if component_id in graded:
                    reported.add(component_id)
                    check_graded_row(row, kind, components[component_id], graded[component_id])
        roots = { self.section: self.root_key() }
        for section in sections_using({ scheme.id for scheme in stored }):
            roots.setdefault(section, section.assessment_scheme_id)
        self.lost = [(component, section) for component, section in lost_grades(self.graph, roots)
            if component.id not in reported]
        for component, section in self.lost:
            if section is self.section:
                self.form_errors.append(gettext('The component %(name)s has grades: it cannot be'
                    ' removed.', name=component.name))
            else:
                self.form_errors.append(gettext('The component %(name)s has grades in'
                    ' %(section)s: its scheme must stay in the assessment of that section.',
                    name=component.name, section=section_label(section)))
        return not self.lost

    # Changes ------------------------------------------------------------------------------------

    def scale_values(self) -> dict:
        """ Return the fields of the scale that count: none while the concepts weigh nothing, and
        only the lock minutes of a locked rubric """
        if not self.concepts_weigh():
            return {}
        names = ('lock_minutes',) if self.rubric_locked else (*RUBRIC_FIELDS, 'lock_minutes')
        return { name: getattr(self, name).data for name in names }

    def store(self) -> list:
        """ Apply the valid form to the schemes in the session, without committing: change the
        stored schemes of the form, make the new ones that the tree uses (owned by the section),
        and make the section use its new scheme. Return the schemes that it changed or made """
        used = set(self.graph.keys(self.root_key()))
        entries = [entry for entry in self.entries if entry.stored or entry.key in used]
        breakdowns = { row.breakdown.data for entry in entries
            for row, kind in zip(entry.rows(), entry.kinds()) if kind == TASKS }
        items = self.rubric_items.store({ rubric_key(ref) for ref in breakdowns },
            { scale_key(ref) for ref in breakdowns })
        schemes = {}
        for entry in entries:
            schemes[entry.key] = entry.stored or AssessmentScheme(
                course_id=self.section.course_id, nested=entry.nested,
                owner_section=self.section)
        for entry in entries:
            values = entry.values(schemes, items)
            if not entry.nested:
                values.update(self.scale_values())
            schemes[entry.key].update(values)
            if entry.stored is None:
                db.session.add(schemes[entry.key])
        if self.root_editable and self.entries[0].stored is None:
            self.section.assessment_scheme = schemes[self.entries[0].key]
        return list(schemes.values())

class SchemeFieldsets:
    """ The schemes of the form of the schemes of a section as its page shows them
    (section_assessment.html): a fieldset each, in the order of the tree of the scheme of the
    section (items), the schemes that the breakdowns of the components may choose besides the
    score (options), the stored components whose tasks have grades (graded), and the rubrics and
    scales of levels after them (rubrics, RubricFieldsets) """

    def __init__(self, form: AssessmentForm):
        self.form = form
        self.items = self.find()
        self.options = self.breakdown_options()
        self.graded = self.graded_numbers()
        self.rubrics = RubricFieldsets(form, self.items)

    def find(self) -> list:
        """ Return the schemes that the page shows, in the order of the tree of the scheme of the
        section: each one as a dict with its fields (the form or a BreakdownForm), ref, stored
        scheme (None for a new one), whether it is editable, its depth, the names of the
        components that it breaks down, and, for a stored one, the other sections that use it or
        the section that owns it (users_of()). The nested schemes of the form that no component
        uses yet go last """
        form = self.form
        editable = { breakdown.form.ref.data: breakdown.form
            for breakdown in form.breakdowns.entries }
        root = { 'fields': form, 'ref': form.ref.data or (f's{form.shown_scheme.id}'
            if form.shown_scheme.id else NEW_ROOT), 'editable': form.root_editable, 'depth': 0,
            'parents': [] }
        root['scheme'] = form.shown_scheme if root['ref'] != NEW_ROOT else None
        fieldsets, pending = [root], [root]
        found = { root['ref']: root }
        while pending and len(fieldsets) <= MAX_BREAKDOWNS:
            parent = pending.pop(0)
            for row in (entry.form for entry in parent['fields'].components.entries):
                ref = row.breakdown.data
                if parse_ref(ref) is None or parent['depth'] >= MAX_DEPTH:
                    continue
                if ref in found:
                    found[ref]['parents'].append(row.name.data)
                    continue
                fieldset = self.breakdown_fieldset(ref, editable.get(ref), len(editable)
                    + len(fieldsets), parent['depth'] + 1)
                if fieldset is not None:
                    fieldset['parents'].append(row.name.data)
                    found[ref] = fieldset
                    fieldsets.append(fieldset)
                    pending.append(fieldset)
        fieldsets += [self.breakdown_fieldset(ref, fields, 0, 1)
            for ref, fields in editable.items() if ref not in found]
        for fieldset in fieldsets:
            fieldset.update(self.users_of(fieldset['scheme']))
        return fieldsets

    def breakdown_fieldset(self, ref: str, fields: BreakdownForm | None, index: int,
            depth: int) -> dict | None:
        """ Return the fieldset of a nested scheme of the page: the given editable fields, or the
        fields of a stored scheme read only, whose names take the given index (the page numbers
        them again), or None for a ref of no stored scheme """
        breakdowns = self.form.breakdowns
        key = parse_ref(ref)
        scheme = db.session.get(AssessmentScheme, key) if isinstance(key, int) else None
        if fields is None:
            if scheme is None or not scheme.nested:
                return None
            fields = BreakdownForm(formdata=None, data=breakdown_data(scheme),
                prefix=f'{breakdowns.name}-{index}-')
        return { 'fields': fields, 'ref': ref, 'scheme': scheme,
            'editable': any(breakdown.form is fields for breakdown in breakdowns.entries),
            'depth': depth, 'parents': [] }

    def users_of(self, scheme: AssessmentScheme | None) -> dict:
        """ Return the section that owns a stored scheme of the page, which makes it read only,
        if it is not this one (its label, or an empty text for a deleted one), or else the other
        sections that use it (their labels), since its changes apply to them too """
        section = self.form.section
        if scheme is None or scheme.id is None:
            return { 'users': [], 'owner': None }
        if scheme.owner_section_id != section.id:
            owner = section_label(scheme.owner_section) if scheme.owner_section else ''
            return { 'users': [], 'owner': owner }
        users = [section_label(user) for user in sections_using({ scheme.id })
            if user.id != section.id]
        return { 'users': users, 'owner': None }

    def breakdown_options(self) -> list:
        """ Return the schemes that the breakdowns of the components may choose besides the
        score: the nested schemes of the page, and the ones with a name of the courses of the
        professor, with their refs, labels, and numbers of tasks """
        options, refs = [], set()
        for fieldset in self.items[1:]:
            fields = fieldset['fields']
            label = fields.name.data or gettext('Breakdown of %(component)s',
                component=', '.join(name for name in fieldset['parents'] if name)
                or gettext('a new component'))
            options.append({ 'ref': fieldset['ref'], 'label': label,
                'task_total': fieldset['scheme'].task_total() if fieldset['scheme'] else 0 })
            refs.add(fieldset['ref'])
        for scheme in available_schemes(self.form.user_id, nested=True):
            if f's{scheme.id}' not in refs:
                options.append({ 'ref': f's{scheme.id}', 'label': scheme.name,
                    'task_total': scheme.task_total() })
        return options

    def graded_numbers(self) -> dict:
        """ Return the stored components of the page whose tasks have grades in some section, as
        {component id: {number, counted}}: the components of tasks, with the number of their last
        graded task and the least number of their best tasks that may count, and the components
        of schemes with grades in the tree of their breakdown, with 0 and 1, which keep their
        breakdown, since the server keeps the graded components in the trees of their sections
        (AssessmentForm.check_grades()) """
        added = [component for fieldset in self.items if fieldset['scheme'] is not None
            for component in fieldset['scheme'].components if component.kind in ADDED_KINDS]
        subtrees = { component.id: [nested.id for nested in component.breakdown.task_components()]
            for component in added if component.kind == SCHEME and component.breakdown }
        components = { component.id: component for component in added
            if component.kind == TASKS }
        numbers = TaskGrade.graded_tasks([*components,
            *(nested_id for ids in subtrees.values() for nested_id in ids)])
        graded = { component_id: { 'number': numbers[component_id],
            'counted': best_counted(component.counted, component.task_count) or 1 }
            for component_id, component in components.items() if component_id in numbers }
        graded.update({ component_id: { 'number': 0, 'counted': 1 }
            for component_id, ids in subtrees.items() if any(nested in numbers for nested in ids) })
        return graded

def changeable_breakdown(key, stored: AssessmentScheme | None, section: CourseSection) -> bool:
    """ Return whether the form of the schemes of the section may change the nested scheme of the
    key (parse_ref()): a new one, or the given stored one, if it is a nested scheme of the
    section """
    if isinstance(key, int):
        return (stored is not None and stored.nested
            and stored.owner_section_id == section.id)
    return key is not None and key != NEW_ROOT

def check_graded_row(row: ComponentForm, kind: str, component, number: int) -> None:
    """ Check the row of a component of tasks whose tasks have grades, up to the task of the given
    number (AssessmentForm.check_grades()): it keeps its breakdown, also its scale, its rubric,
    or its direct grade """
    if kind != TASKS or (rubric_key(row.breakdown.data), scale_key(row.breakdown.data)) != (
            component.rubric_id, component.scale_id):
        row.breakdown.errors.append(gettext('The component has graded tasks already: its'
            ' breakdown cannot change.'))
    elif row.task_count.errors or row.task_count.data is None:
        return
    elif row.task_count.data < number:
        row.task_count.errors.append(gettext('Task %(number)d has grades: the component needs at'
            ' least %(number)d tasks.', number=number))
    elif not row.counted.errors:
        before = best_counted(component.counted, component.task_count)
        after = best_counted(row.counted.data, row.task_count.data)
        if (before or after) and (after or row.task_count.data) < (before or component.task_count):
            row.counted.errors.append(gettext('The tasks of the component have grades: at least'
                ' %(counted)d of them must count.', counted=before or component.task_count))

class SchemeChoiceForm(flask_wtf.FlaskForm):
    """ The scheme with a name that a section uses instead of its own (choose_scheme()) """
    scheme_id = wtforms.IntegerField(validators=[validators.InputRequired()])

def choosable_roots(section: CourseSection, user_id: int) -> list:
    """ Return the schemes with a name of the courses of the professor of the given id that the
    section may use instead of its scheme """
    return [scheme for scheme in available_schemes(user_id, nested=False)
        if scheme.id != section.assessment_scheme_id]

def choose_scheme(section: CourseSection, scheme: AssessmentScheme) -> list:
    """ Make the section use the given scheme, in the session, without committing, if it keeps
    the grades of the tasks of the section in its tree (lost_grades()), and the rubric of the
    concepts once the section assessed them with levels. Return the errors, if it does not """
    errors = []
    if rubric_in_use([section]) and any(scheme.values()[name]
            != section.assessment_scheme.values()[name] for name in RUBRIC_FIELDS):
        errors.append(gettext('The section has assessed concepts: the scheme must have the same'
            ' weights of the dimensions and points of the levels.'))
    for component, _ in lost_grades(SchemeGraph({}), { section: scheme.id }):
        errors.append(gettext('The component %(name)s has grades: it cannot be removed.',
            name=component.name))
    if not errors:
        section.assessment_scheme = scheme
    return errors

def best_counted(counted: int | None, task_count: int) -> int | None:
    """ Return how many of the best tasks of a component count, or None if all of them count """
    return counted if counted is not None and counted < task_count else None

def breakdown_ref(component) -> str:
    """ Return the breakdown of a stored component (AssessmentComponent) as the form gives it: the
    ref of its nested scheme, of its rubric, or of its scale, or empty for a direct grade or no
    component """
    return row_data(component.values())['breakdown'] if component is not None else ''

def component_item(row: ComponentForm, kind: str, model, items: dict):
    """ Return the rubric or the scale (model) of the breakdown of a valid row of a component of
    tasks, taken from the given ones of the form ({key: Rubric or Scale}) or else stored, or None
    for another breakdown """
    key_of = rubric_key if model is Rubric else scale_key
    key = key_of(row.breakdown.data) if kind == TASKS else None
    if key is None:
        return None
    return items.get(key) or db.session.get(model, key)

def row_data(values: dict) -> dict:
    """ Return the data of a row of the form from the values of a component
    (AssessmentComponent.values()): its breakdown as a ref """
    refs = [f'{letter}{values[field]}' for letter, field in (('s', 'breakdown_id'),
        ('r', 'rubric_id'), ('l', 'scale_id')) if values.get(field)]
    return { **values, 'breakdown': refs[0] if refs else '' }

def breakdown_data(scheme: AssessmentScheme) -> dict:
    """ Return the data of the fields of a stored nested scheme """
    values = scheme.values()
    return { 'ref': f's{scheme.id}', 'name': values['name'],
        'description': values['description'],
        'components': [row_data(row) for row in values['components']] }

def form_data(scheme: AssessmentScheme, section: CourseSection, editable: bool) -> dict:
    """ Return the data of the form for the tree of the scheme, shown in the page of the section,
    with its nested schemes, rubrics, and scales of levels that the section owns as editable
    ones, unless none is editable """
    values = scheme.values()
    breakdowns = [breakdown_data(nested) for nested, depth in scheme.walk()
        if depth > 0 and editable and nested.owner_section_id == section.id]
    rubrics, scales = tree_items(scheme) if editable else ([], [])
    return { **values, 'ref': f's{scheme.id}',
        'components': [row_data(row) for row in values['components']],
        'breakdowns': breakdowns[:MAX_BREAKDOWNS],
        'rubrics': [rubric_data(rubric) for rubric in rubrics
            if rubric.owner_section_id == section.id][:MAX_RUBRICS],
        'scales': [scale_data(scale) for scale in scales
            if scale.owner_section_id == section.id][:MAX_SCALES] }

def tree_items(scheme: AssessmentScheme) -> tuple:
    """ Return the rubrics of the components of the tree of the scheme, and the scales of the
    components and of the criteria of the rubrics, each one once, in their order, as ([Rubric],
    [Scale]) """
    components = scheme.task_components()
    rubrics = list(dict.fromkeys(component.rubric for component in components
        if component.rubric is not None))
    scales = list(dict.fromkeys([component.scale for component in components
        if component.scale is not None] + [scale for rubric in rubrics
        for scale in rubric.scales()]))
    return rubrics, scales

def tree_values(scheme: AssessmentScheme) -> dict:
    """ Return the values of the schemes of the tree of the scheme, and of the rubrics and scales
    of levels that its components use, for the activity log """
    rubrics, scales = tree_items(scheme)
    return { 'schemes': [nested.values() for nested, _ in scheme.walk()],
        'rubrics': [rubric.values() for rubric in rubrics],
        'scales': [scale.values() for scale in scales] }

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

def rubric_in_use(sections: list) -> bool:
    """ Return whether some of the sections has assessments of concepts with levels, which used
    the rubric of its scheme, so it cannot change anymore """
    if not sections:
        return False
    return ConceptAssessment.query.filter(or_(*(db.and_(
        ConceptAssessment.course == section.course.name,
        ConceptAssessment.section_code == section_code(section)) for section in sections)),
        or_(*(getattr(ConceptAssessment, dimension).isnot(None) for dimension in DIMENSIONS))
    ).first() is not None

def assessment_form(section: CourseSection, user_id: int, sent: bool = True,
        shown: AssessmentScheme = None) -> AssessmentForm:
    """ Return the form of the schemes of the section, with the values of the tree of its scheme
    or of the given one, which the page shows read only, or the ones of the request if it was
    sent (not for the form of the section) """
    root = section.assessment_scheme
    shown = shown or root
    editable = shown is root and root.owner_section_id == section.id
    # The nested schemes of a request are the ones that it sent, in its order
    return AssessmentForm(**({} if sent else { 'formdata': None }),
        data=form_data(root if sent else shown, section, editable and not sent), section=section,
        shown=root if sent else shown, user_id=user_id, counts=catalog_counts(section),
        rubric_locked=rubric_in_use(sections_using({ root.id })), sent=sent)
