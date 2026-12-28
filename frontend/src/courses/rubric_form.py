""" The rubrics and the scales of levels of the form of the assessment schemes of a section (#229,
courses/assessment_form.py, courses/rubric.py): after the fieldsets of the schemes, a fieldset for
each rubric that a component of the tree uses, with its name, its description, and its criteria in
a table (name, description, scale, and weight; the weights sum 100), and one for each scale that
the components and the criteria use, with its name, its description, whether it is continuous,
and its levels in a table (name, value, and descriptor). The breakdown of a component of tasks
chooses its scale or its rubric, or creates one, and a criterion chooses its scale, or creates
one.

Each rubric or scale of the form has a ref: r and its id, or rn and a number for a new rubric, and
l and its id, or ln and a number for a new scale. Only the ones that the section owns are
editable: the page shows the others read only, also the rubric and the scale of VygOJ, which
assess the concepts by default, with Copy, which makes an editable copy, a new one of the section.
Once a rubric graded a task or a concept in some section, its criteria and the levels of their
scales are read only too (Rubric.used_ids(), Scale.used_ids()), whatever a request sends, with
Copy: only their names and descriptions change. The rows of a table are the entries of a
FieldList, in their order, which replace the stored rows: the grades point to the criteria only
by their positions, which never change once they grade """

import re

import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from courses.assessment_scheme import (CATALOG_KINDS, CONCEPTS, MAX_DESCRIPTION_LENGTH,
    MAX_NAME_LENGTH, TOTAL_WEIGHT, AssessmentScheme)
from courses.rubric import (CONTINUOUS, DISCRETE, MAX_CRITERIA, MAX_LEVELS, MAX_VALUE,
    MIN_LEVELS, VALUE_DECIMALS, Rubric, Scale, available_items, item_name_taken,
    sections_using_items)
from courses.scheme_tree import choosable_trees, section_label
from db import db
from forms import none_if_empty, strip

# The refs of the rubrics and of the scales of the form: r or l and the id of a stored one, or rn
# or ln and a number for a new one, which the page gives
RUBRIC_REF = re.compile(r'r(?P<new>n?)(?P<number>[0-9]{1,9})')
SCALE_REF = re.compile(r'l(?P<new>n?)(?P<number>[0-9]{1,9})')
# Most rubrics and most scales that a request changes or makes
MAX_RUBRICS = 20
MAX_SCALES = 20

def item_key(pattern: re.Pattern, ref: str | None):
    """ Return the key of a rubric or of a scale of a ref of the given pattern: the id of a stored
    one, or the ref of a new one, or None for another text """
    match = pattern.fullmatch(ref or '')
    if match is None:
        return None
    return ref if match['new'] else int(match['number'])

def rubric_key(ref: str | None):
    """ Return the key of the rubric of a ref (item_key()), e.g. of a breakdown """
    return item_key(RUBRIC_REF, ref)

def scale_key(ref: str | None):
    """ Return the key of the scale of a ref (item_key()) """
    return item_key(SCALE_REF, ref)

def ref_field(pattern: re.Pattern) -> wtforms.HiddenField:
    """ Return the hidden field of the ref of a rubric or of a scale """
    return wtforms.HiddenField(filters=[strip], validators=[validators.Optional(),
        validators.Regexp(f'^{pattern.pattern}$')])

def name_field(label) -> wtforms.StringField:
    """ Return the field of the name of a rubric or of a scale, optional """
    return wtforms.StringField(label, filters=[strip, none_if_empty],
        validators=[validators.Length(max=MAX_NAME_LENGTH)])

def text_field(label, maximum: int = MAX_DESCRIPTION_LENGTH, area: bool = True):
    """ Return the field of a text of the form: a description, or the name of a row """
    field = wtforms.TextAreaField if area else wtforms.StringField
    return field(label, filters=[strip], validators=[validators.Length(max=maximum)])

class NumberField(wtforms.FloatField):
    """ A field of a number with decimals, which shows it without needless ones (3, not 3.0) """

    def _value(self) -> str:
        """ Return the text of the field: the one that the request sent, or its number """
        if self.raw_data:
            return self.raw_data[0]
        return '' if self.data is None else f'{self.data:g}'

class CriterionForm(wtforms.Form):
    """ A row of the table of the criteria of a rubric: its name, description, weight, and the ref
    of its scale """
    name = text_field(lazy_gettext('Criterion'), MAX_NAME_LENGTH, area=False)
    description = text_field(lazy_gettext('Description'))
    scale = wtforms.StringField(lazy_gettext('Scale'), filters=[strip],
        validators=[validators.Optional(), validators.Regexp(f'^{SCALE_REF.pattern}$',
            message=lazy_gettext('Choose a scale of the list.'))])
    weight = wtforms.IntegerField(lazy_gettext('Weight'),
        validators=[validators.InputRequired(), validators.NumberRange(0, TOTAL_WEIGHT)])

class LevelForm(wtforms.Form):
    """ A row of the table of the levels of a scale: its name, value (its minimum in a continuous
    scale), and descriptor """
    name = text_field(lazy_gettext('Level'), MAX_NAME_LENGTH, area=False)
    value = NumberField(lazy_gettext('Value'),
        validators=[validators.InputRequired(), validators.NumberRange(0, MAX_VALUE)])
    description = text_field(lazy_gettext('Descriptor'))

class RubricForm(wtforms.Form):
    """ A rubric of the form: its ref, name, description, and criteria """
    ref = ref_field(RUBRIC_REF)
    name = name_field(lazy_gettext('Name of the rubric'))
    description = text_field(lazy_gettext('Description of the rubric'))
    criteria = wtforms.FieldList(wtforms.FormField(CriterionForm), max_entries=MAX_CRITERIA)

class ScaleForm(wtforms.Form):
    """ A scale of the form: its ref, name, description, whether it is continuous (its kind,
    discrete without the box), and levels. A locked scale keeps the stored ones
    (RubricItems.find()), since the page does not send them """
    ref = ref_field(SCALE_REF)
    name = name_field(lazy_gettext('Name of the scale'))
    description = text_field(lazy_gettext('Description of the scale'))
    continuous = wtforms.BooleanField(lazy_gettext('Continuous scale'))
    levels = wtforms.FieldList(wtforms.FormField(LevelForm), max_entries=MAX_LEVELS)

    def kind(self) -> str:
        """ Return the kind of the scale (DISCRETE or CONTINUOUS) """
        return CONTINUOUS if self.continuous.data else DISCRETE

def rubric_data(rubric: Rubric) -> dict:
    """ Return the data of the fields of a stored rubric """
    values = rubric.shown_values()
    return { 'ref': f'r{rubric.id}', 'name': values['name'],
        'description': values['description'], 'criteria': [{ **row,
            'scale': f'l{row["scale_id"]}' } for row in values['criteria']] }

def scale_data(scale: Scale) -> dict:
    """ Return the data of the fields of a stored scale """
    values = scale.shown_values()
    return { **values, 'ref': f'l{scale.id}', 'continuous': values['kind'] == CONTINUOUS }

def rows_of(field_list: wtforms.FieldList) -> list:
    """ Return the forms of the rows of a table of the form """
    return [entry.form for entry in field_list.entries]

def check_row_names(rows: list, empty: str, taken: str) -> None:
    """ Check that each row has a name, which no row before it has, without regard to case: the
    errors go to the field, with the given texts """
    names = set()
    for row in rows:
        if row.name.errors:
            continue
        if not row.name.data:
            row.name.errors.append(empty)
        elif row.name.data.casefold() in names:
            row.name.errors.append(taken)
        names.add((row.name.data or '').casefold())

class ItemEntry:
    """ A rubric or a scale of the form: its fields (RubricForm or ScaleForm), its key (rubric_key()
    or scale_key()), the stored one that it changes (None for a new one), and whether it graded a
    task already, so only its name and description change """

    def __init__(self, fields, key, stored, locked: bool = False):
        self.fields = fields
        self.key = key
        self.stored = stored
        self.locked = locked

class RubricItems:
    """ The rubrics and scales that the form of the schemes of a section (AssessmentForm) changes
    or makes, checked, and the stored ones that its components and criteria may choose """

    def __init__(self, form):
        """ The rubrics and scales of the given AssessmentForm """
        self.form = form
        self.rubrics = []
        self.scales = []
        self.choosable = None

    def find(self) -> list:
        """ Find the rubrics and scales of the form, each one a new one or one of the section, once.
        The criteria of a locked rubric and the kind and levels of a locked scale keep the stored
        ones, whatever the request sent. Return the errors """
        errors = []
        section = self.form.section
        for model, field_list, key_of, entries in (
                (Rubric, self.form.rubrics, rubric_key, self.rubrics),
                (Scale, self.form.scales, scale_key, self.scales)):
            for fields in rows_of(field_list):
                key = key_of(fields.ref.data)
                stored = db.session.get(model, key) if isinstance(key, int) else None
                if key is None or isinstance(key, int) and (stored is None
                        or stored.owner_section_id != section.id):
                    errors.append(gettext('Copy the rubric or scale of another section to change'
                        ' it.'))
                elif any(entry.key == key for entry in entries):
                    errors.append(gettext('The form has a rubric or a scale twice.'))
                else:
                    entries.append(ItemEntry(fields, key, stored))
        used = Rubric.used_ids([entry.key for entry in self.rubrics if entry.stored])
        for entry in self.rubrics:
            entry.locked = entry.key in used
            if entry.locked:
                entry.fields.criteria.process(None, rubric_data(entry.stored)['criteria'])
        used = Scale.used_ids([entry.key for entry in self.scales if entry.stored])
        for entry in self.scales:
            entry.locked = entry.key in used
            if entry.locked:
                data = scale_data(entry.stored)
                entry.fields.continuous.process(None, data['continuous'])
                entry.fields.levels.process(None, data['levels'])
        return errors

    def check(self) -> bool:
        """ Check the rubrics and scales of the form: the ones of other sections are not changed,
        each one is once, with a name that no other one has, and the criteria and levels of the
        ones that did not grade yet follow their rules (check_rubric(), check_scale()). Errors of
        a whole table go to the form_errors of its fieldset, and the others to the form """
        errors = self.find()
        self.form.form_errors += sorted(set(errors), key=errors.index)
        self.check_names()
        checks = [self.check_rubric(entry) for entry in self.rubrics if not entry.locked]
        checks += [self.check_scale(entry) for entry in self.scales if not entry.locked]
        return not errors and all(checks) and not any(entry.fields.name.errors
            for entry in (*self.rubrics, *self.scales))

    def check_names(self) -> None:
        """ Check that no other rubric has the name of each rubric of the form, and no other scale
        the name of each scale, without regard to case """
        for model, entries, error in ((Rubric, self.rubrics, gettext('Another rubric has this'
                ' name.')), (Scale, self.scales, gettext('Another scale has this name.'))):
            names = set()
            for entry in entries:
                field = entry.fields.name
                if field.errors or not field.data:
                    continue
                if field.data.casefold() in names or item_name_taken(model, field.data,
                        entry.stored.id if entry.stored else None):
                    field.errors.append(error)
                names.add(field.data.casefold())

    def check_rubric(self, entry: ItemEntry) -> bool:
        """ Check the criteria of a rubric: at least one, each one with a name that no criterion
        before it has and a scale that the form may choose, and weights that sum TOTAL_WEIGHT """
        fields = entry.fields
        rows = rows_of(fields.criteria)
        if not rows:
            fields.form_errors.append(gettext('A rubric has at least one criterion.'))
        check_row_names(rows, gettext('Write the name of the criterion.'),
            gettext('Another criterion has this name.'))
        for row in rows:
            if not row.scale.errors and not self.may_choose_scale(scale_key(row.scale.data)):
                row.scale.errors.append(gettext('Choose a scale of the list.'))
        weights = [row.weight for row in rows]
        if rows and not any(field.errors for field in weights) and sum(field.data
                for field in weights) != TOTAL_WEIGHT:
            fields.form_errors.append(gettext('The weights of the criteria must sum'
                ' %(total)d%%.', total=TOTAL_WEIGHT))
        return not fields.form_errors and not any(row.errors for row in rows)

    @staticmethod
    def check_scale(entry: ItemEntry) -> bool:
        """ Check the levels of a scale: from MIN_LEVELS to MAX_LEVELS, each one with a name that no
        level before it has, and a value higher than the one of the level before it, the first
        one 0 in a continuous scale """
        fields = entry.fields
        rows = rows_of(fields.levels)
        if len(rows) < MIN_LEVELS:
            fields.form_errors.append(gettext('A scale has at least %(count)d levels.',
                count=MIN_LEVELS))
        check_row_names(rows, gettext('Write the name of the level.'),
            gettext('Another level has this name.'))
        values = [row.value for row in rows]
        if rows and not any(field.errors for field in values):
            for lower, higher in zip(values, values[1:]):
                if higher.data <= lower.data:
                    higher.errors.append(gettext('The value of a level must be higher than the'
                        ' one of the level before it.'))
            if fields.continuous.data and values[0].data != 0:
                values[0].errors.append(gettext('The first level of a continuous scale starts'
                    ' at 0.'))
        return not fields.form_errors and not any(row.errors for row in rows)

    def may_choose_rubric(self, key) -> bool:
        """ Return whether a component may be graded with the rubric of the key: a rubric of the
        form, or a stored one of the trees that the page shows, or one with a name of the courses
        of the professor, or the one of VygOJ """
        if not isinstance(key, int):
            return key is not None and any(entry.key == key for entry in self.rubrics)
        return key in self.choosable_ids()[0]

    def may_choose_scale(self, key) -> bool:
        """ Return whether a component or a criterion may use the scale of the key: a scale of the
        form, or a stored one of the components of the trees that the page shows or of the
        rubrics that a component may choose, or one of available_items() """
        if not isinstance(key, int):
            return key is not None and any(entry.key == key for entry in self.scales)
        return key in self.choosable_ids()[1]

    def choosable_ids(self) -> tuple:
        """ Return the ids of the stored rubrics and of the stored scales that the form may choose,
        as ({rubric id}, {scale id}), read once """
        if self.choosable is None:
            form = self.form
            shown = db.session.get(AssessmentScheme, form.shown.data) \
                if isinstance(form.shown.data, int) else form.shown_scheme
            components = [component for tree in choosable_trees(form.section, shown,
                form.user_id) for component in tree.graded_components()]
            rubrics = { component.rubric for component in components if component.rubric }
            rubrics |= { entry.stored for entry in self.rubrics if entry.stored }
            rubrics |= set(available_items(Rubric, form.section, form.user_id))
            scales = { criterion.scale for rubric in rubrics for criterion in rubric.criteria }
            scales |= { component.scale for component in components if component.scale }
            scales |= { entry.stored for entry in self.scales if entry.stored }
            scales |= set(available_items(Scale, form.section, form.user_id))
            self.choosable = ({ rubric.id for rubric in rubrics },
                { scale.id for scale in scales })
        return self.choosable

    def store(self, used_rubrics: set, used_scales: set) -> tuple:
        """ Apply the valid rubrics and scales of the form to the session, without committing:
        change the stored ones, and make the new ones that the components use (the given keys of
        rubrics and of scales) and their criteria, and the new scales of the criteria, owned by
        the section. Return the rubrics and the scales, by their keys, as ({key: Rubric}, {key:
        Scale}) """
        section = self.form.section
        rubric_entries = [entry for entry in self.rubrics
            if entry.stored or entry.key in used_rubrics]
        used_scales = set(used_scales) | { scale_key(row.scale.data) for entry in rubric_entries
            if not entry.locked for row in rows_of(entry.fields.criteria) }
        scales = {}
        for entry in self.scales:
            if entry.stored or entry.key in used_scales:
                fields = entry.fields
                scale = entry.stored or Scale(course_id=section.course_id, owner_section=section)
                scale.update({ 'name': fields.name.data, 'description': fields.description.data
                    or '', 'kind': fields.kind(), 'levels': [{ 'name': row.name.data,
                    'value': round(row.value.data, VALUE_DECIMALS),
                    'description': row.description.data or '' }
                    for row in rows_of(fields.levels)] }, entry.locked)
                scales[entry.key] = scale
                db.session.add(scale)
        rubrics = {}
        for entry in rubric_entries:
            fields = entry.fields
            rubric = entry.stored or Rubric(course_id=section.course_id, owner_section=section)
            rubric.update({ 'name': fields.name.data, 'description': fields.description.data
                or '', 'criteria': [{ 'name': row.name.data, 'description': row.description.data
                or '', 'weight': row.weight.data, 'scale': scales.get(scale_key(row.scale.data))
                or db.session.get(Scale, scale_key(row.scale.data)) }
                for row in rows_of(fields.criteria)] }, entry.locked)
            rubrics[entry.key] = rubric
            db.session.add(rubric)
        return rubrics, scales

class RubricFieldsets:
    """ The rubrics and scales of the form of the schemes of a section as its page shows them
    (section_assessment.html): a fieldset each, the rubrics in the order of the components of the
    schemes of the page that use them, then the scales in the order of the components and of the
    criteria that use them, the ones of the form that nothing uses yet last (rubrics, scales),
    the options of the breakdowns and of the scales of the criteria (rubric_options,
    scale_options), and the ref of the rubric of VygOJ (builtin_ref) """

    def __init__(self, form, schemes: list):
        """ The rubrics and scales of the given AssessmentForm, whose schemes the page shows as
        the given fieldsets (SchemeFieldsets.items) """
        self.form = form
        # Most rows of the tables, for the page
        self.max_criteria = MAX_CRITERIA
        self.max_levels = MAX_LEVELS
        # The rubric of VygOJ, which assesses the concepts by default
        self.builtin_ref = f'r{Rubric.builtin().id}'
        components = component_choices(form, schemes)
        self.rubrics = self.find(Rubric, rubric_key, form.rubrics, components)
        self.scales = self.find(Scale, scale_key, form.scales, components + [(row.scale.data,
            row.name.data) for fieldset in self.rubrics
            for row in rows_of(fieldset['fields'].criteria)])
        self.rubric_options = self.options(self.rubrics, Rubric, 'r')
        self.scale_options = self.options(self.scales, Scale, 'l')

    def find(self, model, key_of, field_list, choices: list) -> list:
        """ Return the fieldsets of the rubrics or scales (model, key_of, and the field_list of the
        form) that the rows of the given choices choose ([(ref, name of the row)]), in their
        order, and then the ones of the form that none chooses: each one a dict with its fields
        (from the form, or else stored, read only), ref, stored one (None for a new one), whether
        it is editable and locked, the names of the rows that choose it (parents), and the notes
        of its users (users_of()) """
        editable = { fields.ref.data: fields for fields in rows_of(field_list) }
        fieldsets = chosen_items(model, key_of, editable, choices)
        used = model.used_ids([fieldset['stored'].id for fieldset in fieldsets
            if fieldset['stored'] is not None])
        for index, fieldset in enumerate(fieldsets):
            stored = fieldset['stored']
            if fieldset['fields'] is None:
                fieldset['fields'] = stored_fields(model, stored,
                    f'{field_list.name}-{len(editable) + index}-')
            fieldset['locked'] = stored is not None and stored.id in used
            fieldset['title'] = fieldset_title('rubric' if model is Rubric else 'scale',
                fieldset['fields'].name.data, fieldset['parents'])
            fieldset['builtin'] = stored is not None and stored.is_builtin()
            fieldset.update(self.users_of(model, stored))
        return fieldsets

    def users_of(self, model, stored) -> dict:
        """ Return the section that owns a stored rubric or scale of the page, which makes it read
        only, if it is not this one (its label, or an empty text for a deleted one), or else the
        other sections whose trees use it, since its changes apply to them too """
        section = self.form.section
        if stored is None:
            return { 'users': [], 'owner': None }
        if stored.owner_section_id != section.id:
            return { 'users': [], 'owner': section_label(stored.owner_section)
                if stored.owner_section else '' }
        ids = ({ stored.id }, ()) if model is Rubric else ((), { stored.id })
        return { 'users': [section_label(user) for user in sections_using_items(*ids)
            if user.id != section.id], 'owner': None }

    def options(self, fieldsets: list, model, letter: str) -> list:
        """ Return the rubrics or scales that the page may choose: the ones of its fieldsets, and
        the ones with a name that the professor may choose, with their refs and labels """
        options = [{ 'ref': fieldset['ref'],
            'label': fieldset['fields'].name.data or fieldset['title'] } for fieldset in fieldsets]
        refs = { option['ref'] for option in options }
        options += [{ 'ref': f'{letter}{item.id}', 'label': item.shown(item.name) }
            for item in available_items(model, self.form.section, self.form.user_id)
            if f'{letter}{item.id}' not in refs]
        return options

    def blank_rubric(self) -> RubricForm:
        """ Return an empty rubric with a criterion, whose fields have __rubric__ in place of its
        position in the form, which the page writes when it adds the rubric """
        return RubricForm(formdata=None, data={ 'criteria': [{}] },
            prefix=f'{self.form.rubrics.name}-__rubric__-')

    def blank_criterion(self) -> CriterionForm:
        """ Return an empty criterion, whose fields have __index__ in place of its position, which
        the page writes when it adds the row """
        return CriterionForm(formdata=None,
            prefix=f'{self.form.rubrics.name}-__rubric__-criteria-__index__-')

    def blank_level(self) -> LevelForm:
        """ Return an empty level, whose fields have __index__ in place of its position """
        return LevelForm(formdata=None,
            prefix=f'{self.form.scales.name}-__scale__-levels-__index__-')

    def blank_scale(self) -> ScaleForm:
        """ Return an empty discrete scale with MIN_LEVELS levels, whose fields have __scale__ in
        place of its position in the form """
        return ScaleForm(formdata=None, data={ 'continuous': False,
            'levels': [{ 'value': value } for value in range(MIN_LEVELS)] },
            prefix=f'{self.form.scales.name}-__scale__-')

def component_choices(form, schemes: list) -> list:
    """ Return the breakdowns of the components of the schemes of the page ([(ref, name of the
    component)]), of the given AssessmentForm and fieldsets (SchemeFieldsets.items). The concepts
    choose a rubric only in a course that has them """
    choices = []
    for fieldset in schemes:
        kinds = CATALOG_KINDS if fieldset['depth'] == 0 else ()
        for index, row in enumerate(rows_of(fieldset['fields'].components)):
            if index >= len(kinds):
                choices.append((row.breakdown.data, row.name.data))
            elif kinds[index] == CONCEPTS and form.concepts_shown():
                choices.append((row.breakdown.data, gettext('Concepts')))
    return choices

def chosen_items(model, key_of, editable: dict, choices: list) -> list:
    """ Return the rubrics or scales (model, key_of) that the rows of the given choices choose
    ([(ref, name of the row)]), in their order, and then the ones of the form (editable, their
    fields by ref) that none chooses, as item_fieldset() gives them, with the names of the rows
    that choose them (parents) """
    found = {}
    for ref, name in choices:
        # A row without a ref of a rubric or scale (a direct grade, a nested scheme) chooses none
        if key_of(ref) is None:
            continue
        if ref not in found:
            fieldset = item_fieldset(model, key_of, ref, editable.get(ref))
            if fieldset is None:
                continue
            found[ref] = fieldset
        found[ref]['parents'].append(name)
    for ref, fields in editable.items():
        if ref not in found:
            found[ref] = item_fieldset(model, key_of, ref, fields)
    return list(found.values())

def item_fieldset(model, key_of, ref: str, fields) -> dict | None:
    """ Return the fieldset of a rubric or of a scale (model, key_of) of the page by its ref: its
    fields of the form (None if the form does not have it), ref, stored one (None for a new one),
    whether it is editable, and the names of the rows that choose it, none yet; or None if it is
    neither in the form nor stored """
    key = key_of(ref)
    stored = db.session.get(model, key) if isinstance(key, int) else None
    if fields is None and stored is None:
        return None
    return { 'fields': fields, 'ref': ref, 'stored': stored, 'editable': fields is not None,
        'parents': [] }

def stored_fields(model, stored, prefix: str) -> RubricForm | ScaleForm:
    """ Return the fields of a stored rubric or scale (model) that the form does not have, read
    only, with the given prefix """
    if model is Rubric:
        return RubricForm(formdata=None, data=rubric_data(stored), prefix=prefix)
    return ScaleForm(formdata=None, data=scale_data(stored), prefix=prefix)

def fieldset_title(kind: str, name: str | None, parents: list) -> str:
    """ Return the title of the fieldset of a nested scheme, rubric, or scale (kind) of the page:
    its type and its name, or, while it has none, the name of the first component or criterion that
    chooses it (parents) and how many more do, which labels its option too, so the title is short
    however many use it. rubric-fieldsets.js and assessment.js write the same titles """
    names = [parent for parent in parents if parent]
    if not name and names:
        name = names[0] if len(names) == 1 else f'{names[0]} +{len(names) - 1}'
    if kind == 'scheme':
        return gettext('Scheme of %(name)s', name=name) if name else gettext('New scheme')
    if kind == 'rubric':
        return gettext('Rubric of %(name)s', name=name) if name else gettext('New rubric')
    return gettext('Scale of %(name)s', name=name) if name else gettext('New scale')
