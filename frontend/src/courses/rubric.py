""" The rubrics and the scales of levels of the assessment tasks (#229): a component of tasks of an
assessment scheme (courses/assessment_scheme.py) takes a score from 0 to 100 for each task, its
direct grade, a scale, whose level grades the whole task, as a rubric of one criterion, or a
rubric, whose criteria (at most MAX_CRITERIA) share the grade of the task by their weights, which
sum 100, and the professor grades each criterion with a level of its scale.
A scale has at most MAX_LEVELS levels, each with its name, its value, and its descriptor, which the
criteria that use it share: in a discrete scale the professor chooses a level, whose fraction is
its value ÷ the value of the top level (e.g. 0 to 3), and in a continuous one the professor types
a value from 0 to 100 in the range of a level, from its minimum (its value) up to the minimum of
the next one, and whose fraction is the value ÷ 100 (e.g. the bands of a final grade). The grade
of a task is the sum of the weights of the criteria × their fractions, a criterion without value
counting 0, or the fraction of the value of its scale × 100.

Rubrics and scales belong to the section that made them, or to its team (#176), as the schemes:
only its page changes them, and with a name other sections may use them. Once a
rubric or a scale grades a task of some section (used_ids()), its criteria and the levels of its
scales cannot change, only their names and descriptions: the stored grades would mean something
else. Copy makes a new one to change.

VygOJ has a rubric and a scale of its own, without course nor section, which its migration stores
and nobody changes: the ones that assess the concepts of the sections (#228) whose scheme does not
choose another rubric (concepts_rubric()). Their texts are stored in English and the pages show
them in the language of the user (shown_values(), shown()). Any component or criterion may use
them. See "Rubrics and scales" in design/readme.adoc """

import math

from flask_babel import gettext, lazy_gettext

from courses.assessment_scheme import (CONCEPTS, MAX_DESCRIPTION_LENGTH, MAX_NAME_LENGTH,
    TOTAL_WEIGHT, AssessmentComponent, AssessmentScheme, TeamItem, owner_check)
from courses.concept_assessment import MAX_CRITERION_VALUE, ConceptAssessment
from courses.course_section import CourseSection, section_code
from courses.scheme_tree import (MAX_LISTED, abandoned_condition, available_condition,
    remove_unused, sections_using)
from courses.task_grade import MAX_CRITERION_VALUES, MAX_SCORE, SCORE_DECIMALS, TaskGrade
from db import db

# Most criteria of a rubric, and most levels of a scale (#229)
MAX_CRITERIA = MAX_CRITERION_VALUES
MAX_LEVELS = 10
# Fewest levels of a scale: one level would always give the same fraction
MIN_LEVELS = 2
# Kinds of scales: the professor chooses one of their levels, or types a value from 0 to 100
DISCRETE = 'discrete'
CONTINUOUS = 'continuous'
SCALE_KINDS = (DISCRETE, CONTINUOUS)
# Values of the levels and of the criteria: from 0 to MAX_VALUE, with VALUE_DECIMALS
MAX_VALUE = MAX_CRITERION_VALUE
VALUE_DECIMALS = 2
# The texts of the rubric and of the scale of VygOJ, as its migration stores them, for the catalogs
# of translations: the names, descriptions, criteria, and levels
BUILTIN_TEXTS = (lazy_gettext('Dynamic assessment'),
    lazy_gettext('Dynamic assessment of a concept in an interview'),
    lazy_gettext('Explains'), lazy_gettext('Explains the concept in their own words'),
    lazy_gettext('Applies'), lazy_gettext('Applies the concept to solve a problem'),
    lazy_gettext('Transfers'), lazy_gettext('Transfers the concept to a new situation'),
    lazy_gettext('Mediation'), lazy_gettext('The help that the student needed'),
    lazy_gettext('Does not achieve it yet'), lazy_gettext('Achieves it with much help'),
    lazy_gettext('Achieves it with little help'), lazy_gettext('Achieves it without help'))

def check_number(value) -> float:
    """ Return the value as a number from 0 to MAX_VALUE rounded to VALUE_DECIMALS, or raise
    ValueError if it is not such a number (JSON gives int, float, or bool) """
    if (not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value)
            or not 0 <= value <= MAX_VALUE):
        raise ValueError('invalid value')
    return round(float(value), VALUE_DECIMALS)

def translated(values):
    """ Return the values of a rubric or of a scale of VygOJ (values()) with their texts in the
    language of the user, all but the kind of a scale """
    if isinstance(values, dict):
        return { key: value if key == 'kind' else translated(value)
            for key, value in values.items() }
    if isinstance(values, list):
        return [translated(value) for value in values]
    # The empty text would give the header of the catalog
    return gettext(values) if values and isinstance(values, str) else values

class SharedItem(TeamItem):
    """ What rubrics and scales share: VygOJ provides one of each, whose texts the pages show in the
    language of the user """
    # Whether it is the one of VygOJ, which the migrations of the database store
    provided = db.Column(db.Boolean, nullable=False, default=False, server_default='false')

    def values(self) -> dict:
        """ Return the fields that the professor fills, for the form of the schemes and the
        activity log """
        raise NotImplementedError

    def is_builtin(self) -> bool:
        """ Return whether it is the rubric or the scale of VygOJ, which nobody changes """
        return bool(self.provided)

    def shown(self, text: str | None) -> str:
        """ Return a text of the rubric or of the scale, of its criteria, or of its levels, as the
        pages show it """
        return (translated(text) if self.is_builtin() else text) or ''

    def shown_values(self) -> dict:
        """ Return its values (values()) with the texts that the pages show """
        return translated(self.values()) if self.is_builtin() else self.values()

    @classmethod
    def builtin(cls):
        """ Return the rubric or the scale of VygOJ """
        return db.session.scalars(db.select(cls).where(cls.provided.is_(True))).one()

class Scale(SharedItem, db.Model):
    """ A scale of levels, discrete or continuous, which components of tasks and the criteria of
    rubrics use """
    __tablename__ = 'scales'
    __table_args__ = (
        db.CheckConstraint("name <> ''", name='scales_name_check'),
        db.CheckConstraint('kind IN (' + ', '.join(f"'{kind}'" for kind in SCALE_KINDS) + ')',
            name='scales_kind_check'),
        owner_check('scales'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # The section that made it, the only one that changes it, or None for a scale of a team, or
    # after the section is deleted
    owner_section_id = db.Column(db.Integer,
        db.ForeignKey('course_sections.id', ondelete='SET NULL'), index=True)
    # Its name, unique without regard to case, so other sections choose it, or None for a scale
    # that only its section uses; and what it assesses, or empty
    name = db.Column(db.String(MAX_NAME_LENGTH))
    description = db.Column(db.String(MAX_DESCRIPTION_LENGTH), nullable=False, server_default='')
    # One of SCALE_KINDS
    kind = db.Column(db.String(16), nullable=False)
    levels = db.relationship('ScaleLevel', order_by='ScaleLevel.position',
        cascade='all, delete-orphan', passive_deletes=True)
    owner_section = db.relationship(CourseSection)

    def top(self) -> float:
        """ Return the value of a whole criterion: the one of the top level of a discrete scale,
        or MAX_VALUE in a continuous one """
        return self.levels[-1].value if self.kind == DISCRETE else MAX_VALUE

    def fraction(self, value: float) -> float:
        """ Return the fraction of a criterion that a valid value of the scale gives """
        return value / self.top() if self.top() > 0 else 0

    def score(self, value: float | None) -> float | None:
        """ Return the score of a task graded with the scale from its checked value: its fraction
        × MAX_SCORE, or None without value """
        if value is None:
            return None
        return round(min(max(self.fraction(value) * MAX_SCORE, 0), MAX_SCORE), SCORE_DECIMALS)

    def check_value(self, value) -> float:
        """ Return a value of the scale, of a criterion or of a task, rounded, or raise ValueError
        if it is not one: the value of a level of a discrete scale, or a number from 0 to
        MAX_VALUE """
        number = check_number(value)
        if self.kind == DISCRETE and all(level.value != number for level in self.levels):
            raise ValueError('not a level of the scale')
        return number

    def grading(self) -> tuple:
        """ Return what the scores of its grades depend on: two scales with the same ones, whatever
        their texts say, give a value the same score """
        return self.kind, tuple(level.value for level in self.levels)

    def level_of(self, value: float | None):
        """ Return the level of a value of the scale (ScaleLevel), or None: the level of that value
        in a discrete scale, or the highest one whose minimum the value reaches in a continuous
        one """
        if value is None:
            return None
        if self.kind == DISCRETE:
            return next((level for level in self.levels if level.value == value), None)
        return next((level for level in reversed(self.levels) if level.value <= value), None)

    def values(self) -> dict:
        """ Return the fields of the scale that the professor fills, for the form of the schemes
        and the activity log """
        return { 'scale_id': self.id, 'name': self.name, 'description': self.description or '',
            'kind': self.kind, 'levels': [{ 'name': level.name, 'value': level.value,
                'description': level.description or '' } for level in self.levels] }

    def update(self, values: dict, locked: bool) -> None:
        """ Change the scale to the given values, as values() gives them, already checked: its
        name and description, and, unless it is locked, its kind and its levels, the rows of the
        levels changed in their positions """
        self.name = values['name']
        self.description = values['description']
        if locked:
            return
        self.kind = values['kind']
        rows = values['levels']
        levels = self.levels[:len(rows)]
        levels += [ScaleLevel() for _ in range(len(rows) - len(levels))]
        for position, (level, row) in enumerate(zip(levels, rows)):
            level.position = position
            level.name = row['name']
            level.value = row['value']
            level.description = row['description']
        self.levels = levels

    @staticmethod
    def used_ids(scale_ids) -> set:
        """ Return the ids of the given scales that graded a task or a concept of some section: a
        rubric in use has them (Rubric.used_ids()), or a grade of a component that uses one has its
        value """
        if not scale_ids:
            return set()
        rubrics = Rubric.used_ids(rubric_ids_of_scales(scale_ids))
        used = set(db.session.scalars(db.select(RubricCriterion.scale_id).where(
            RubricCriterion.scale_id.in_(scale_ids), RubricCriterion.rubric_id.in_(rubrics))))
        return used | set(db.session.scalars(db.select(AssessmentComponent.scale_id).join(TaskGrade,
            TaskGrade.component_id == AssessmentComponent.id).where(
            AssessmentComponent.scale_id.in_(scale_ids),
            TaskGrade.scale_value.is_not(None)).distinct()))

class ScaleLevel(db.Model):
    """ A level of a scale: its name, its value, and its descriptor, which tells what a student
    shows at this level """
    __tablename__ = 'scale_levels'
    __table_args__ = (
        # Deferred, so the levels of a scale may change their positions in a transaction
        db.UniqueConstraint('scale_id', 'position', name='scale_levels_position_key',
            deferrable=True, initially='DEFERRED'),
        db.CheckConstraint(f'position BETWEEN 0 AND {MAX_LEVELS - 1}',
            name='scale_levels_position_check'),
        db.CheckConstraint("name <> ''", name='scale_levels_name_check'),
        db.CheckConstraint(f'value BETWEEN 0 AND {MAX_VALUE}', name='scale_levels_value_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    scale_id = db.Column(db.Integer, db.ForeignKey('scales.id', ondelete='CASCADE'),
        nullable=False)
    # Its place in the scale, from 0, the lowest level first
    position = db.Column(db.SmallInteger, nullable=False)
    name = db.Column(db.String(MAX_NAME_LENGTH), nullable=False)
    # The value of the level in a discrete scale, or its minimum in a continuous one; the values
    # go up from a level to the next one
    value = db.Column(db.Float, nullable=False)
    # Its descriptor, for the professor and the students, or empty
    description = db.Column(db.String(MAX_DESCRIPTION_LENGTH), nullable=False, server_default='')

class Rubric(SharedItem, db.Model):
    """ A rubric: its criteria, whose weights share the grade of a task or of a concept """
    __tablename__ = 'rubrics'
    __table_args__ = (
        db.CheckConstraint("name <> ''", name='rubrics_name_check'),
        owner_check('rubrics'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # The section that made it, its name, and its description, as the ones of a scale
    owner_section_id = db.Column(db.Integer,
        db.ForeignKey('course_sections.id', ondelete='SET NULL'), index=True)
    name = db.Column(db.String(MAX_NAME_LENGTH))
    description = db.Column(db.String(MAX_DESCRIPTION_LENGTH), nullable=False, server_default='')
    criteria = db.relationship('RubricCriterion', order_by='RubricCriterion.position',
        cascade='all, delete-orphan', passive_deletes=True)
    owner_section = db.relationship(CourseSection)

    def check_values(self, values) -> list:
        """ Return the values of the criteria of a grade (unchecked), each one checked by its
        scale (Scale.check_value()), or None, or raise ValueError if they are not a list of a
        value for each criterion """
        if not isinstance(values, list) or len(values) != len(self.criteria):
            raise ValueError('not a value for each criterion')
        return [None if value is None else criterion.scale.check_value(value)
            for criterion, value in zip(self.criteria, values)]

    def score(self, values: list | None) -> float | None:
        """ Return the score of a task from the checked values of its criteria: the sum of the
        weights of the criteria × their fractions, from 0 to MAX_SCORE, a criterion without value
        counting 0, or None if none has a value """
        if values is None or all(value is None for value in values):
            return None
        total = sum(criterion.weight * criterion.scale.fraction(value)
            for criterion, value in zip(self.criteria, values) if value is not None)
        return round(min(max(total * MAX_SCORE / TOTAL_WEIGHT, 0), MAX_SCORE), SCORE_DECIMALS)

    def grading(self) -> tuple:
        """ Return what the scores of its grades depend on, and the names of its criteria, which
        tell what each value is about: the values of a rubric serve in another one with the same
        ones """
        return tuple((criterion.name, criterion.weight, criterion.scale.grading())
            for criterion in self.criteria)

    def scales(self) -> list:
        """ Return the scales of the criteria, each one once, in their order """
        found = {}
        for criterion in self.criteria:
            found.setdefault(criterion.scale_id, criterion.scale)
        return list(found.values())

    def values(self) -> dict:
        """ Return the fields of the rubric that the professor fills, for the form of the schemes
        and the activity log """
        return { 'rubric_id': self.id, 'name': self.name, 'description': self.description or '',
            'criteria': [{ 'name': criterion.name, 'description': criterion.description or '',
                'weight': criterion.weight, 'scale_id': criterion.scale_id }
                for criterion in self.criteria] }

    def update(self, values: dict, locked: bool) -> None:
        """ Change the rubric to the given values, as values() gives them but with the scale of
        each criterion (a Scale) in place of its id, already checked: its name and description,
        and, unless it is locked, its criteria, the rows changed in their positions """
        self.name = values['name']
        self.description = values['description']
        if locked:
            return
        rows = values['criteria']
        criteria = self.criteria[:len(rows)]
        criteria += [RubricCriterion() for _ in range(len(rows) - len(criteria))]
        for position, (criterion, row) in enumerate(zip(criteria, rows)):
            criterion.position = position
            criterion.name = row['name']
            criterion.description = row['description']
            criterion.weight = row['weight']
            criterion.scale = row['scale']
        self.criteria = criteria

    @staticmethod
    def used_ids(rubric_ids) -> set:
        """ Return the ids of the given rubrics that graded a task or a concept of some section: a
        grade of a component that uses it, or an assessment of a concept of a section whose scheme
        assesses the concepts with it, has values of its criteria """
        if not rubric_ids:
            return set()
        graded = set(db.session.scalars(db.select(AssessmentComponent.rubric_id).join(TaskGrade,
            TaskGrade.component_id == AssessmentComponent.id).where(
            AssessmentComponent.rubric_id.in_(rubric_ids),
            TaskGrade.criterion_values.is_not(None)).distinct()))
        sections = db.session.execute(db.select(AssessmentComponent.rubric_id,
            CourseSection).join(CourseSection,
            CourseSection.assessment_scheme_id == AssessmentComponent.scheme_id).where(
            AssessmentComponent.kind == CONCEPTS,
            AssessmentComponent.rubric_id.in_(rubric_ids))).all()
        assessed = assessed_sections([section for _, section in sections])
        return graded | { rubric_id for rubric_id, section in sections if section in assessed }

class RubricCriterion(db.Model):
    """ A criterion of a rubric: its name, its description, its weight, and the scale of its
    levels """
    __tablename__ = 'rubric_criteria'
    __table_args__ = (
        db.UniqueConstraint('rubric_id', 'position', name='rubric_criteria_position_key',
            deferrable=True, initially='DEFERRED'),
        db.CheckConstraint(f'position BETWEEN 0 AND {MAX_CRITERIA - 1}',
            name='rubric_criteria_position_check'),
        db.CheckConstraint("name <> ''", name='rubric_criteria_name_check'),
        db.CheckConstraint(f'weight BETWEEN 0 AND {TOTAL_WEIGHT}',
            name='rubric_criteria_weight_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    rubric_id = db.Column(db.Integer, db.ForeignKey('rubrics.id', ondelete='CASCADE'),
        nullable=False)
    position = db.Column(db.SmallInteger, nullable=False)
    name = db.Column(db.String(MAX_NAME_LENGTH), nullable=False)
    description = db.Column(db.String(MAX_DESCRIPTION_LENGTH), nullable=False, server_default='')
    # Integer percentage of the grade of a task
    weight = db.Column(db.SmallInteger, nullable=False)
    # The scale of its levels, which is not deleted while a criterion uses it
    scale_id = db.Column(db.Integer, db.ForeignKey('scales.id'), nullable=False, index=True)
    scale = db.relationship(Scale)

def concepts_rubric(scheme: AssessmentScheme) -> Rubric:
    """ Return the rubric that assesses the concepts of the sections that use the scheme: the one
    of its component of the concepts, or else the one of VygOJ """
    concepts = scheme.concepts_component()
    return concepts.rubric if concepts and concepts.rubric else Rubric.builtin()

def assessed_sections(sections: list) -> set:
    """ Return the given sections (CourseSection) that have assessments of concepts with values,
    which used the rubric of the concepts of their scheme, so it cannot change anymore """
    codes = { section: (section.course_name, section_code(section)) for section in sections }
    assessed = ConceptAssessment.assessed_sections(set(codes.values()))
    return { section for section, code in codes.items() if code in assessed }

def available_items(model, section: CourseSection, user_id: int) -> list:
    """ Return the rubrics or the scales (model) with a name that the professor of the given id may
    choose for the section (available_condition()), and the one of VygOJ, by their names, at most
    MAX_LISTED """
    return db.session.scalars(db.select(model).where(
        db.or_(model.provided.is_(True), available_condition(model, section, user_id)),
        model.name.is_not(None)).order_by(db.func.lower(model.name), model.id)
        .limit(MAX_LISTED)).all()

def tree_items(scheme: AssessmentScheme) -> tuple:
    """ Return the rubrics of the components of the tree of the scheme, but the one of VygOJ that
    the concepts take without another one, and the scales of the components and of the criteria of
    the rubrics, each one once, in their order, as ([Rubric], [Scale]) """
    components = scheme.graded_components()
    rubrics = list(dict.fromkeys(component.rubric for component in components
        if component.rubric is not None))
    scales = list(dict.fromkeys([component.scale for component in components
        if component.scale is not None] + [scale for rubric in rubrics
        for scale in rubric.scales()]))
    return rubrics, scales

def item_name_taken(model, name: str, item_id: int | None = None) -> bool:
    """ Return whether a rubric or a scale (model) other than the one of the given id has the
    name, without regard to case """
    query = db.select(model.id).where(db.func.lower(model.name) == name.lower())
    if item_id is not None:
        query = query.where(model.id != item_id)
    return db.session.scalars(query.limit(1)).first() is not None

def sections_using_items(rubric_ids, scale_ids=()) -> list:
    """ Return the sections whose tree of schemes has a component graded with some of the rubrics or
    scales of the given ids (schemes_with_items()) """
    return sections_using(schemes_with_items(rubric_ids, scale_ids))

def schemes_with_items(rubric_ids, scale_ids=()) -> set:
    """ Return the ids of the schemes with a component graded with some of the rubrics of the given
    ids, or with some of the scales of the given ids, directly or in a criterion of its rubric """
    rubric_ids = set(rubric_ids) | rubric_ids_of_scales(scale_ids)
    conditions = [column.in_(ids) for column, ids in ((AssessmentComponent.rubric_id, rubric_ids),
        (AssessmentComponent.scale_id, set(scale_ids))) if ids]
    return set(db.session.scalars(db.select(AssessmentComponent.scheme_id).where(
        db.or_(*conditions)))) if conditions else set()

def rubric_ids_of_scales(scale_ids) -> set:
    """ Return the ids of the rubrics that have a criterion with some of the scales of the given
    ids """
    if not scale_ids:
        return set()
    return set(db.session.scalars(db.select(RubricCriterion.rubric_id).where(
        RubricCriterion.scale_id.in_(scale_ids))))

def remove_unused_items(section_ids=()) -> None:
    """ Delete the rubrics that no component uses anymore, and then the scales that no criterion nor
    component uses, after a change of the ones of the sections of the given ids, or after the
    deletion of a section (abandoned_condition()), but the ones of VygOJ """
    used_rubrics = db.select(AssessmentComponent.rubric_id).where(
        AssessmentComponent.rubric_id.is_not(None))
    for rubric in db.session.scalars(db.select(Rubric).where(
            abandoned_condition(Rubric, section_ids), Rubric.provided.is_(False),
            Rubric.id.not_in(used_rubrics))).all():
        db.session.delete(rubric)
    db.session.flush()
    # NOT IN is never true for a list with NULL
    used_scales = db.select(AssessmentComponent.scale_id).where(
        AssessmentComponent.scale_id.is_not(None))
    for scale in db.session.scalars(db.select(Scale).where(
            abandoned_condition(Scale, section_ids), Scale.provided.is_(False),
            Scale.id.not_in(db.select(RubricCriterion.scale_id)),
            Scale.id.not_in(used_scales))).all():
        db.session.delete(scale)
    db.session.flush()

def delete_unused_schemes():
    """ Delete the schemes, rubrics, and scales that nothing uses anymore after the deletion of a
    section, of the team that owned them, or of a user, which the database left without owner """
    db.session.flush()
    db.session.expire_all()
    remove_unused()
    remove_unused_items()

# Names are unique without regard to case
db.Index('scales_name_key', db.func.lower(Scale.name), unique=True)
db.Index('rubrics_name_key', db.func.lower(Rubric.name), unique=True)
