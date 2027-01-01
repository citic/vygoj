""" The form of the assessment scheme of a section (#229), in the Assessment tab of its page
(section.html): a fieldset for the scheme of the section and one for each nested scheme
of its tree (courses/scheme_tree.py), which one Apply changes at once, so every scheme and the tree
stay valid. The scheme of the section has its name, its description, and its components in a
table, a row each, the two of the catalog first (exercises and concepts, whose numbers of tasks
come from the version of the course of the section), and the components that the professor adds
below them, with their weights, which sum 100, and the minutes that close an assessment of a
concept. A nested scheme has the same fields, without the catalog nor the minutes. The breakdown
of the concepts is a rubric, the one of VygOJ unless the professor chooses another one, which
cannot change once a section that uses the scheme assessed concepts with it (concepts_locked()).
The breakdown of each added component is a score for each task (a component of tasks,
its direct grade), a scale of levels or a rubric for each task (a component of tasks too,
courses/rubric_form.py, whose rubrics and scales follow the schemes in the form), or a nested
scheme (a component of a scheme), chosen among the nested schemes of the tree, the ones with a
name that the professor may choose (available_schemes()), and the new ones of the form.

Each scheme of the form has a ref: s and its id, or n and a number for a new one (n0, a copy of
the scheme of the section). Only the schemes that the section owns are editable, or the ones of its
team for who coordinates its course (#176), unless they grade a section that the professor does not
configure (SchemeOwner.may_change()): the page shows the others read only, with Copy, which makes an
editable copy, a new scheme of the section or team. What the coordinator applies is the assessment
of every section of the team, which must keep its grades too. The coordinator chooses which of the
added components of the scheme of the sections are in the team (in_team), and the own breakdowns of
the section in the other ones (courses/section_breakdown.py) are editable for its professors, though
the rest of the form is read only for them. The
rows of a table are the entries of a FieldList, in their order; the kind of each one comes from
its position and its breakdown, never from the request. The changes keep the grades of the tasks
(courses/task_grade.py) of every section that uses the schemes: a component with grades is not
removed, nor changes its breakdown (its scale or rubric too), nor loses its graded tasks, nor
counts fewer of its best ones, and its scheme stays in the tree of those sections
(check_grades()). SectionController applies it (POST /section/<id>/assessment) """

import re

import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext, ngettext
from wtforms import validators

from courses.assessment_scheme import (ADDED_KINDS, CATALOG_KINDS, CONCEPTS, MAX_BREAKDOWNS,
    MAX_COMPONENTS, MAX_DEPTH, MAX_DESCRIPTION_LENGTH, MAX_LOCK_MINUTES, MAX_NAME_LENGTH,
    MAX_TASKS, MIN_LOCK_MINUTES, RUBRIC_KINDS, SCHEME, TASKS, TOTAL_WEIGHT, AssessmentScheme)
from courses.course_controller import CourseController
from courses.course_section import section_numbers
from courses.material_points import weights_of
from courses.rubric import Rubric, Scale, assessed_sections, concepts_rubric, tree_items
from courses.rubric_form import (MAX_RUBRICS, MAX_SCALES, RubricFieldsets,
    RubricForm, RubricItems, ScaleForm, fieldset_title, rubric_data, rubric_key, scale_data,
    scale_key)
from courses.scheme_owner import SchemeOwner
from courses.scheme_tree import (SchemeGraph, available_schemes, choosable_trees, lost_grades,
    name_taken, section_label, sections_using)
from courses.section_breakdown import section_scheme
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
ROOT_FIELDS = ('ref', 'name', 'description', 'components', 'lock_minutes')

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

def parse_ref(ref: str | None):
    """ Return the key of the scheme of a ref in SchemeGraph: the id of a stored scheme, or the
    ref of a new one, or None for no ref """
    match = REF.fullmatch(ref or '')
    if match is None:
        return None
    return int(match['number']) if match['kind'] == 's' else ref

class ComponentForm(wtforms.Form):
    """ A row of the table of the components of a scheme. The components of the catalog take only
    their weight and description, and the concepts also the ref of their rubric; the other ones
    also their name, whether they are in the team, in the scheme of its sections, and their
    breakdown: none (a score for each task) or the ref of a scale or of
    a rubric for a component of tasks, with their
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
    in_team = wtforms.BooleanField(lazy_gettext('In the teaching team'), default=True)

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
    one), whether it is nested, and whether its rows tell which components are in the team """

    def __init__(self, fields, key, stored: AssessmentScheme | None, nested: bool):
        self.fields = fields
        self.key = key
        self.stored = stored
        self.nested = nested
        self.shows_team = not nested and fields.owner.shows_team

    def is_in_team(self, row: ComponentForm, kind: str) -> bool:
        """ Return whether the component of the row is in the team, as every one is but the ones
        that the coordinator left out of it """
        return row.in_team.data if self.shows_team and kind in ADDED_KINDS else True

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

    def keep_unsent_breakdowns(self, current: AssessmentScheme) -> None:
        """ Give each row whose breakdown was not sent (a breakdown with grades, disabled in the
        page) the breakdown of its stored component, found by its id (its nested scheme or its
        rubric), or else the score of each task: WTForms would keep the one of the object data,
        which FieldList pairs with the rows by their order, so a row added above it would shift
        them. The concepts keep the rubric of the current scheme of the section, also in a copy of
        it """
        stored = { component.id: component for component in self.stored.components } \
            if self.stored else {}
        for row, kind, component_id in zip(self.rows(), self.kinds(), self.component_ids()):
            if row.breakdown.raw_data == []:
                row.breakdown.data = breakdown_ref(current.concepts_component()
                    if kind == CONCEPTS else stored.get(component_id))

    def graph_rows(self) -> list:
        """ Return the rows of the scheme for SchemeGraph """
        return [{ 'component_id': component_id, 'kind': kind, 'name': row.name.data,
            'task_count': row.task_count.data if kind == TASKS else None,
            'breakdown': parse_ref(row.breakdown.data) if kind == SCHEME else None,
            'in_team': self.is_in_team(row, kind) }
            for row, kind, component_id in zip(self.rows(), self.kinds(), self.component_ids())]

    def values(self, schemes: dict, items: tuple) -> dict:
        """ Return the values of the valid scheme for AssessmentScheme.update(), with the scheme of
        the breakdown of each component of a scheme, taken from the given schemes ({key:
        AssessmentScheme}) or else stored, and the rubric or the scale of each component that has
        one (None for the concepts assessed with the rubric of VygOJ), taken from the given rubrics
        and scales of the form (({key: Rubric}, {key: Scale})) or else stored """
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
                'scale': component_item(row, kind, Scale, items[1]),
                'in_team': self.is_in_team(row, kind) })
        return { 'name': self.fields.name.data, 'description': self.fields.description.data or '',
            'components': rows }

class AssessmentForm(flask_wtf.FlaskForm):
    """ The schemes of the tree of the scheme of a section that its professor changes: the scheme
    of the section (its name, description, components, and the minutes that close an assessment of
    a concept) and its nested schemes (breakdowns). A request with more rows than
    MAX_COMPONENTS, or more schemes than MAX_BREAKDOWNS, keeps the first ones """
    ref = ref_field()
    name = scheme_name_field()
    description = scheme_description_field()
    components = wtforms.FieldList(wtforms.FormField(ComponentForm),
        min_entries=len(CATALOG_KINDS), max_entries=MAX_COMPONENTS)
    # Optional, since the page of a course without concepts does not have it (check_lock())
    lock_minutes = wtforms.IntegerField(lazy_gettext('Minutes that close an assessment of a'
        ' concept'), validators=[validators.Optional(),
        validators.NumberRange(MIN_LOCK_MINUTES, MAX_LOCK_MINUTES)])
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

    def __init__(self, *args, owner: SchemeOwner, shown: AssessmentScheme, sent: bool, **kwargs):
        """ The form of the schemes of the section of the owner, which are the ones of all its
        sections if it is a team, showing the tree of the given scheme (the one of the section, or
        another one that the professor may choose, read only), and whether the request sent it """
        super().__init__(*args, **kwargs)
        self.owner = owner
        self.section = owner.section
        self.shown_scheme = shown
        # The number of tasks of each component of the catalog in the version of the course of the
        # section ({kind: count}, None if it cannot be loaded)
        self.counts = catalog_counts(owner.sections)
        data = kwargs.get('data', {})
        if sent:
            # A read-only scheme of the section is not sent: it keeps its values. Who only changes
            # its own breakdowns cannot send it
            self.root_editable = owner.team.may_configure and bool(self.ref.raw_data
                or self.components.entries[0].form.weight.raw_data)
            if not self.root_editable:
                for name in ROOT_FIELDS:
                    getattr(self, name).process(None, data.get(name))
        else:
            self.root_editable = (shown is self.section.assessment_scheme
                and owner.may_change(shown))
        self.entries = None
        self.graph = None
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
        """ Return whether the course has concepts, so the form shows their rubric and the
        minutes that close their assessments """
        return bool(self.counts.get(CONCEPTS))

    def concepts_locked(self) -> bool:
        """ Return whether the rubric of the concepts cannot change, since a section that would
        take the change has assessed concepts with it: some section that uses the scheme, or, in a
        copy of the scheme of another section, only this one, or the ones of the team """
        users = self.owner.users(self.section.assessment_scheme)
        if self.ref.data == NEW_ROOT:
            users = [section for section in users if section in self.owner.sections]
        return bool(assessed_sections(users))

    # Checks -------------------------------------------------------------------------------------

    def validate(self, extra_validators=None) -> bool:
        """ Check the fields, and the rules between them: the refs of the schemes and their names
        (check_schemes()), the rubrics and the scales of levels (RubricItems.check()), the rows of
        each scheme (check_components()), the minutes of the concepts (check_lock()), the tree and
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
        lock = self.check_lock() if self.root_editable else True
        tree = valid and schemes and all(checks) and self.check_tree()
        return valid and schemes and rubrics and all(checks) and lock and tree

    def check_schemes(self) -> bool:
        """ Find the schemes of the form (entries): the scheme of the section, if it is editable,
        and its nested schemes, each one a new one or a scheme that the professor may change here,
        once, with a name that no other scheme has. Errors go to form_errors and to the names """
        self.entries = []
        errors, read_only = [], gettext('This scheme is read only: copy it to change it.')
        if self.root_editable:
            root = self.root_entry()
            if root.stored is not None and (root.key != self.section.assessment_scheme_id
                    or not self.owner.may_change(root.stored)):
                errors.append(read_only)
            self.entries.append(root)
        for breakdown in self.breakdowns.entries:
            fields = breakdown.form
            key = parse_ref(fields.ref.data)
            stored = db.session.get(AssessmentScheme, key) if isinstance(key, int) else None
            if not changeable_breakdown(key, stored, self.owner):
                errors.append(read_only)
            elif any(entry.key == key for entry in self.entries):
                errors.append(gettext('The form has a scheme twice.'))
            else:
                self.entries.append(SchemeEntry(fields, key, stored, True))
        self.form_errors += sorted(set(errors), key=errors.index)
        for entry in self.entries:
            entry.keep_unsent_breakdowns(self.section.assessment_scheme)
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
        tree); the concepts take a rubric (check_concepts_row()); and the weights sum
        TOTAL_WEIGHT. Errors go to the field, and the one of the sum to form_errors. Only the
        fields without errors are compared """
        rows, form = entry.rows(), entry.fields
        names = { gettext('Exercises').casefold(), gettext('Concepts').casefold() }
        for row, kind in zip(rows, entry.kinds()):
            if kind in ADDED_KINDS:
                self.check_added_row(row, kind, names, entry)
            elif kind == CONCEPTS:
                self.check_concepts_row(row)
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

    def check_concepts_row(self, row: ComponentForm) -> None:
        """ Check the row of the concepts: its breakdown is a rubric that the form may choose, or
        empty for the one of VygOJ, and stays the one of the scheme of the section once it is
        locked (concepts_locked()) """
        if row.breakdown.errors:
            return
        key = rubric_key(row.breakdown.data)
        if row.breakdown.data and not self.rubric_items.may_choose_rubric(key):
            row.breakdown.errors.append(gettext('Choose a breakdown of the list.'))
        elif ((key or Rubric.builtin().id) != concepts_rubric(self.section.assessment_scheme).id
                and self.concepts_locked()):
            row.breakdown.errors.append(gettext('Some concepts were assessed already: their rubric'
                ' cannot change.'))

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
        the scheme that the page showed, or one of available_schemes() """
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
                for tree in choosable_trees(self.section, shown, self.owner.user_id)
                for scheme, depth in tree.walk() if depth > 0 }
            self.choosable |= { scheme.id
                for scheme in available_schemes(self.section, self.owner.user_id, nested=True) }
        return self.choosable

    def check_lock(self) -> bool:
        """ Check that the form has the minutes that close an assessment of a concept, if the
        course has concepts """
        field = self.lock_minutes
        if self.concepts_shown() and field.data is None and not field.errors:
            field.errors.append(gettext('This field is required.'))
        return not field.errors

    def root_key(self):
        """ Return the key of the scheme of the section after the change """
        return self.entries[0].key if self.root_editable else self.section.assessment_scheme_id

    def check_tree(self) -> bool:
        """ Check the schemes as the change would leave them (SchemeGraph): the tree of the
        scheme of the section, also with the own breakdowns of each section of the team, and of
        each nested scheme of the form (no scheme inside itself, nor too deep), the components of
        schemes without tasks, which weigh nothing, and the grades of the tasks (check_grades())
        and of the concepts (check_moved_concepts()) """
        self.graph = SchemeGraph({ entry.key: entry.graph_rows() for entry in self.entries })
        errors = [self.graph.check(key, nested=False) for key
            in self.graph.section_keys(self.owner.changed_sections, self.root_key())]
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
        # Both checks run, so the page shows all the errors at once
        checks = [self.check_grades(), self.check_moved_concepts()]
        return all(checks) and not any(row.errors for entry in self.entries
            for row in entry.rows())

    def check_moved_concepts(self) -> bool:
        """ Check that the sections of the team that would leave the scheme that they use now for
        this one keep the rubric of their concepts, if they assessed them already. The rubric of
        the ones that use this scheme is checked in its row (check_concepts_row()) """
        rubric = concepts_rubric(self.section.assessment_scheme).id
        if self.root_editable:
            row = self.entries[0].rows()[CATALOG_KINDS.index(CONCEPTS)]
            rubric = rubric_key(row.breakdown.data) or Rubric.builtin().id
        error = other_rubric_error(self.owner.to_move(), rubric)
        self.form_errors += [error] if error else []
        return error is None

    def check_grades(self) -> bool:
        """ Check that the change keeps the grades of the tasks of every section that uses its
        schemes: the row of each component with grades stays a component of tasks, with at least
        the number of its last graded task, and with as many tasks that count, if only its best
        ones counted or count now (a change of all of them to all of them is a change of the
        number of tasks), and it stays in the tree of each section with its grades
        (lost_grades()), also in the ones of the team that would take this scheme. Errors go to the
        field, and the ones of the components that leave a tree to form_errors """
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
        roots = dict.fromkeys(self.owner.changed_sections, self.root_key())
        for section in sections_using({ scheme.id for scheme in stored }):
            roots.setdefault(section, section.assessment_scheme_id)
        errors = lost_errors([(component, section) for component, section
            in lost_grades(self.graph, roots) if component.id not in reported], self.owner)
        self.form_errors += errors
        return not errors

    # Changes ------------------------------------------------------------------------------------

    def store(self) -> AssessmentScheme:
        """ Apply the valid form to the schemes in the session, without committing: change the
        stored schemes of the form, and make the new ones that the tree uses, owned by the section
        or team. Return the scheme that the section, or all the ones of the team, must use then
        (SchemeOwner.apply()) """
        roots = self.graph.section_keys(self.owner.changed_sections, self.root_key())
        used = { key for root in roots for key in self.graph.keys(root) }
        entries = [entry for entry in self.entries if entry.stored or entry.key in used]
        breakdowns = { row.breakdown.data for entry in entries
            for row, kind in zip(entry.rows(), entry.kinds()) if kind in RUBRIC_KINDS }
        items = self.rubric_items.store({ rubric_key(ref) for ref in breakdowns },
            { scale_key(ref) for ref in breakdowns })
        schemes = {}
        for entry in entries:
            schemes[entry.key] = entry.stored or AssessmentScheme(nested=entry.nested,
                **self.owner.fields())
        for entry in entries:
            values = entry.values(schemes, items)
            if not entry.nested and self.lock_minutes.data is not None:
                values['lock_minutes'] = self.lock_minutes.data
            schemes[entry.key].update(values)
            if entry.stored is None:
                db.session.add(schemes[entry.key])
        return schemes[self.entries[0].key] if self.root_editable \
            else self.section.assessment_scheme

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
        components that it breaks down, its title, and, for a stored one, the other
        sections that use it or who owns it (SchemeOwner.notes()). Who coordinates the course sees
        the breakdowns of the team in the components, and the own ones of the section after them, if
        they teach it. The nested schemes of the form that no component uses yet go last """
        form = self.form
        editable = { breakdown.form.ref.data: breakdown.form
            for breakdown in form.breakdowns.entries }
        root = { 'fields': form, 'ref': form.ref.data or (f's{form.shown_scheme.id}'
            if form.shown_scheme.id else NEW_ROOT), 'editable': form.root_editable, 'depth': 0,
            'parents': [] }
        root['scheme'] = form.shown_scheme if root['ref'] != NEW_ROOT else None
        fieldsets, found = [root], { root['ref']: root }
        self.find_nested(root, editable, fieldsets, found)
        titles = self.own_titles()
        for ref in titles:
            if ref not in found:
                found[ref] = self.breakdown_fieldset(ref, editable.get(ref), len(editable)
                    + len(fieldsets), 1)
                fieldsets.append(found[ref])
                self.find_nested(found[ref], editable, fieldsets, found)
        fieldsets += [self.breakdown_fieldset(ref, fields, 0, 1)
            for ref, fields in editable.items() if ref not in found]
        for fieldset in fieldsets:
            fieldset.update(form.owner.notes(fieldset['scheme']))
            fieldset['own_title'] = titles.get(fieldset['ref'])
            fieldset['title'] = fieldset['own_title'] or fieldset_title('scheme',
                fieldset['fields'].name.data, fieldset['parents'])
        if not form.name.data:
            root['title'] = gettext('Assessment components')
        return fieldsets

    def find_nested(self, top: dict, editable: dict, fieldsets: list, found: dict) -> None:
        """ Add to the fieldsets the ones of the nested schemes below the given one that they do not
        have yet (found, {ref: fieldset}), from the given fields of the editable ones ({ref:
        BreakdownForm}) """
        pending = [top]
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

    def own_titles(self) -> dict:
        """ Return the titles of the own breakdowns of the section that the page shows, by their
        refs: none in the preview of another scheme """
        form, section = self.form, self.form.section
        if form.shown_scheme is not section.assessment_scheme:
            return {}
        own = form.owner.own_schemes()
        return { f's{own[component.id].id}': gettext('Scheme of %(name)s in section %(number)s',
            name=component.name, number=section.padded_number())
            for component in section.assessment_scheme.components if component.id in own }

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

    def breakdown_options(self) -> list:
        """ Return the schemes that the breakdowns of the components may choose besides the
        score: the nested schemes of the page, and the ones with a name that the professor may
        choose, with their refs, labels, and numbers of tasks """
        options, refs = [], set()
        for fieldset in self.items[1:]:
            fields = fieldset['fields']
            options.append({ 'ref': fieldset['ref'],
                'label': fields.name.data or fieldset['title'],
                'task_total': fieldset['scheme'].task_total() if fieldset['scheme'] else 0 })
            refs.add(fieldset['ref'])
        for scheme in available_schemes(self.form.section, self.form.owner.user_id, nested=True):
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

def changeable_breakdown(key, stored: AssessmentScheme | None, owner: SchemeOwner) -> bool:
    """ Return whether the form of the schemes of the owner may change the nested scheme of the
    key (parse_ref()): a new one, or the given stored one, if it is a nested scheme that the
    professor may change """
    if isinstance(key, int):
        return stored is not None and stored.nested and owner.may_change(stored)
    return key is not None and key != NEW_ROOT

def lost_errors(lost: list, owner: SchemeOwner) -> list:
    """ Return the errors of the components with grades that a change would take out of the trees
    of some sections (lost_grades()): the ones of the team, by the name of the component, and the
    other ones that use a changed scheme """
    errors, by_name = [], {}
    for component, section in lost:
        if section in owner.changed_sections:
            by_name.setdefault(component.name, []).append(section)
        else:
            errors.append(gettext('The component %(name)s has grades in %(section)s: its scheme'
                ' must stay in the assessment of that section.', name=component.name,
                section=section_label(section)))
    if len(owner.changed_sections) == 1:
        return [gettext('The component %(name)s has grades: it cannot be removed.', name=name)
            for name in by_name] + errors
    return [ngettext('Section %(numbers)s has grades in the component %(name)s, which it would'
        ' lose with this assessment.', 'Sections %(numbers)s have grades in the component'
        ' %(name)s, which they would lose with this assessment.', len(sections), name=name,
        numbers=section_numbers(sections)) for name, sections in by_name.items()] + errors

def other_rubric_error(sections: list, rubric) -> str | None:
    """ Return the error of the given sections that assessed concepts already with another rubric
    than the one of the given key, or None """
    assessed = assessed_sections(sections)
    others = [section for section in sections if section in assessed
        and concepts_rubric(section.assessment_scheme).id != rubric]
    return ngettext('Section %(numbers)s has assessed concepts already with another rubric: the'
        ' scheme must assess them with the same one.', 'Sections %(numbers)s have assessed concepts'
        ' already with another rubric: the scheme must assess them with the same one.',
        len(others), numbers=section_numbers(others)) if others else None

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
    """ The scheme with a name that a section, or all the ones of a team, use instead of their own
    (scheme_errors()) """
    scheme_id = wtforms.IntegerField(validators=[validators.InputRequired()])

def choosable_roots(owner: SchemeOwner) -> list:
    """ Return the schemes with a name that the logged professor may choose for the section, or
    for all the ones of its team, instead of its scheme """
    if not owner.team.may_configure:
        return []
    return [scheme for scheme in available_schemes(owner.section, owner.user_id, nested=False)
        if scheme.id != owner.section.assessment_scheme_id]

def scheme_errors(owner: SchemeOwner, scheme: AssessmentScheme) -> list:
    """ Return why the section, or some of the ones of its team, cannot use the given scheme: its
    tree does not have a component of tasks with their grades (lost_grades()), or assesses the
    concepts with another rubric than the one that they used already """
    error = other_rubric_error(owner.sections, concepts_rubric(scheme).id)
    return ([error] if error else []) + lost_errors(lost_grades(SchemeGraph({}),
        dict.fromkeys(owner.sections, scheme.id)), owner)

def best_counted(counted: int | None, task_count: int) -> int | None:
    """ Return how many of the best tasks of a component count, or None if all of them count """
    return counted if counted is not None and counted < task_count else None

def breakdown_ref(component) -> str:
    """ Return the breakdown of a stored component (AssessmentComponent) as the form gives it: the
    ref of its nested scheme, of its rubric, or of its scale, or empty for a direct grade, the
    exercises, or no component """
    return row_data(component.values())['breakdown'] if component is not None else ''

def component_item(row: ComponentForm, kind: str, model, items: dict):
    """ Return the rubric or the scale (model) of the breakdown of a valid row of a component of
    tasks or of the concepts, taken from the given ones of the form ({key: Rubric or Scale}) or
    else stored, or None for another breakdown, or for the rubric of VygOJ in the concepts, which
    is their default """
    key_of = rubric_key if model is Rubric else scale_key
    key = key_of(row.breakdown.data) if kind in RUBRIC_KINDS else None
    if key is None:
        return None
    item = items.get(key) or db.session.get(model, key)
    return None if kind == CONCEPTS and item.is_builtin() else item

def row_data(values: dict) -> dict:
    """ Return the data of a row of the form from the values of a component
    (AssessmentComponent.values()): its breakdown as a ref, the one of the rubric of VygOJ for
    concepts without another one """
    if values['kind'] == CONCEPTS and not values.get('rubric_id'):
        return { **values, 'breakdown': f'r{Rubric.builtin().id}' }
    refs = [f'{letter}{values[field]}' for letter, field in (('s', 'breakdown_id'),
        ('r', 'rubric_id'), ('l', 'scale_id')) if values.get(field)]
    return { **values, 'breakdown': refs[0] if refs else '' }

def breakdown_data(scheme: AssessmentScheme) -> dict:
    """ Return the data of the fields of a stored nested scheme """
    values = scheme.values()
    return { 'ref': f's{scheme.id}', 'name': values['name'],
        'description': values['description'],
        'components': [row_data(row) for row in values['components']] }

def form_data(scheme: AssessmentScheme, owner: SchemeOwner, sent: bool) -> dict:
    """ Return the data of the form for the tree of the scheme, shown in the page of the section of
    the owner, with its nested schemes, rubrics, and scales of levels that the professor may change
    as editable ones, unless the request sent them: the ones of the scheme, if it is editable, and
    the ones of the own breakdowns of the section, but none in the preview of another scheme. In a
    section without a repo, or a team without any, which has neither exercises nor concepts, they
    weigh nothing, whatever the scheme had while it had one """
    is_current = scheme is owner.section.assessment_scheme
    editable = not sent and is_current and owner.may_change(scheme)
    values = (owner.shown_scheme() if is_current else scheme).values()
    if not owner.has_repo and editable:
        for row in values['components'][:len(CATALOG_KINDS)]:
            row['weight'] = 0
    trees = [*([scheme] if editable else []),
        *(owner.own_schemes().values() if is_current and not sent else ())]
    nested = [item for tree in trees for item, _ in tree.walk() if item is not scheme]
    items = [tree_items(tree) for tree in trees]
    rubrics, scales = (list(dict.fromkeys(item for found in items for item in found[position]))
        for position in (0, 1))
    return { **values, 'ref': f's{scheme.id}',
        'components': [row_data(row) for row in values['components']],
        'breakdowns': [breakdown_data(item) for item in dict.fromkeys(nested)
            if owner.may_change(item)][:MAX_BREAKDOWNS],
        'rubrics': [rubric_data(rubric) for rubric in rubrics
            if owner.may_change(rubric)][:MAX_RUBRICS],
        'scales': [scale_data(scale) for scale in scales
            if owner.may_change(scale)][:MAX_SCALES] }

def tree_values(section) -> dict:
    """ Return the values of the schemes of the tree of the scheme of the section, with its own
    breakdowns, and of the rubrics and scales of levels that its components use, for the activity
    log """
    scheme = section_scheme(section)
    rubrics, scales = tree_items(scheme)
    return { 'schemes': [nested.values() for nested, _ in scheme.walk()],
        'rubrics': [rubric.values() for rubric in rubrics],
        'scales': [scale.values() for scale in scales] }

def course_counts(course) -> dict:
    """ Return the number of assessment tasks of each component of the catalog in the course
    (vyg.Course): its problems and pages, and its concepts, that weigh something, as
    {kind: count} """
    weights = weights_of(CourseController.material_values(course))
    concepts = course.concept_map.concepts.values() if course.concept_map else []
    return { 'exercises': sum(1 for weight in weights.values() if weight > 0),
        'concepts': sum(1 for concept in concepts if concept.weight > 0) }

def catalog_counts(sections: list) -> dict:
    """ Return the number of assessment tasks of each component of the catalog in the version of
    the course that the given sections of a team show (course_counts()), the largest one if they
    show several versions, or None for each one if some version cannot be loaded """
    versions = { (section.course_id, section.commit): section for section in sections }
    courses = [CourseController.section_course(section) for section in versions.values()]
    if None in courses:
        return dict.fromkeys(CATALOG_KINDS)
    counts = [course_counts(course) for course in courses]
    return { kind: max(count[kind] for count in counts) for kind in CATALOG_KINDS }

def assessment_form(owner: SchemeOwner, sent: bool = True,
        shown: AssessmentScheme = None) -> AssessmentForm:
    """ Return the form of the schemes of the section of the owner, with the values of the tree of
    its scheme or of the given one, which the page shows read only, or the ones of the request if
    it was sent (not for the form of the section) """
    root = owner.section.assessment_scheme
    shown = shown or root
    # The nested schemes of a request are the ones that it sent, in its order
    return AssessmentForm(**({} if sent else { 'formdata': None }),
        data=form_data(root if sent else shown, owner, sent), owner=owner,
        shown=root if sent else shown, sent=sent)
