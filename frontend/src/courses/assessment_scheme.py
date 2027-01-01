""" The assessment scheme of a section (#228, #229): how its professor grades its students, chosen
in the Assessment tab of the page of the section (courses/assessment_form.py). Its components
weigh the grade of a student in the section (courses/section_grade.py): the two of the catalog of
the course, always the first ones, the progress in its exercises and the grade of the concepts of
its concept map, and the ones that the professor adds, each one a number of assessment tasks (e.g.
14 quizzes) of which the best ones of each student may count, graded with a score each, with a
scale of levels, or with a rubric (courses/rubric.py), or a nested scheme that breaks it down
(e.g. Projects in Project 1, 40%, and Project 2, 60%), whose components share its weight. The
concepts are assessed with a rubric too (courses/concept_assessment.py), the one of VygOJ unless
their component has another one (concepts_rubric() of courses/rubric.py), and the scheme has the
minutes without changes that close an assessment of a concept.
Grades and achievements are computed from the scheme each time a page shows them, so a change
applies at once to every section that uses it, also to the assessments recorded before it.

Each new section has a scheme of its own, which it owns: only its page changes it. Once somebody
coordinates its course (#176), the sections of the team share the scheme that the coordinator
applies, which the team owns (courses/scheme_owner.py). A scheme with a name may be used by other
sections, as their scheme or as the breakdown of a component, and the grades of the assessment
tasks point to the rows of its components, which are changed in place, never made again. The
coordinator may leave some components out of the team (in_team), which each section may break down
in its own way, so read the scheme of a section with section_scheme() of
courses/section_breakdown.py (#255). A nested scheme has no components of the catalog, and schemes
nest at most MAX_DEPTH levels below the one of a section, without cycles (courses/scheme_tree.py).
See "Assessment schemes" in design/readme.adoc """

from sqlalchemy.orm import declared_attr

from db import db
from courses.section_grade import COMPONENT_WEIGHTS

# Kinds of the components of the catalog of the course, the first ones of every scheme, in this
# order: the progress in the exercises and the grade of the concepts
CONCEPTS = 'concepts'
CATALOG_KINDS = ('exercises', CONCEPTS)
# Kinds of the components that the professor adds: a number of assessment tasks, and a nested
# scheme, their breakdown
TASKS = 'tasks'
SCHEME = 'scheme'
ADDED_KINDS = (TASKS, SCHEME)
COMPONENT_KINDS = (*CATALOG_KINDS, *ADDED_KINDS)
# Kinds of the components that take a rubric
RUBRIC_KINDS = (TASKS, CONCEPTS)
# Most components of a scheme, and most assessment tasks of a component of tasks (the ones of the
# catalog have as many as the course)
MAX_COMPONENTS = 10
MAX_TASKS = 100
# Most levels of nested schemes below the scheme of a section, and most nested schemes in the tree
# of the scheme of a section, which its page shows at once
MAX_DEPTH = 3
MAX_BREAKDOWNS = 20
# Most characters of the names and of the descriptions of a scheme and of a component
MAX_NAME_LENGTH = 60
MAX_DESCRIPTION_LENGTH = 1000
# Weights are integer percentages: the ones of the components sum TOTAL_WEIGHT
TOTAL_WEIGHT = 100
# The minutes without changes that close an assessment of a concept: their range, and the ones of a
# new scheme
MIN_LOCK_MINUTES, MAX_LOCK_MINUTES = 1, 24 * 60
DEFAULT_LOCK_MINUTES = 120
# Fields of a component, as the form of the scheme and the activity log name them
COMPONENT_FIELDS = ('component_id', 'kind', 'task_count', 'counted', 'name', 'description',
    'weight', 'breakdown_id', 'rubric_id', 'scale_id', 'in_team')

def owner_check(table: str) -> db.CheckConstraint:
    """ Return the constraint of the owner of the rows of the table of a model of TeamItem: a
    section or a team, never both """
    return db.CheckConstraint('owner_section_id IS NULL OR owner_team_id IS NULL',
        name=f'{table}_owner_check')

class TeamItem:
    """ The part of the schemes, rubrics, and scales (courses/rubric.py) about the team that owns
    them, once somebody coordinates the course of the section that made them. Each model has its
    owner_section_id. An item without any owner lost it, while other sections use it, and nobody
    changes it """
    # The team of teaching_teams, or None for an item of a section, or after the team is deleted
    owner_team_id = db.Column(db.Integer, db.ForeignKey('teaching_teams.id', ondelete='SET NULL'),
        index=True)

    @declared_attr
    def owner_team(self):
        """ The TeachingTeam of owner_team_id """
        return db.relationship('TeachingTeam')

class SchemeTree:
    """ What the pages and the grades read of a scheme and of the nested schemes below it: of an
    AssessmentScheme, or of one as a section sees it (SectionScheme of
    courses/section_breakdown.py) """
    # What both have: the columns of the scheme, and its components
    id = name = description = nested = lock_minutes = None
    components = ()

    def component_weights(self) -> tuple:
        """ Return the weight of each component in the grade, as ((key, weight), ...) in the
        order of the pages (AssessmentComponent.key()) """
        return tuple((component.key(), component.weight) for component in self.components)

    def component_names(self) -> dict:
        """ Return the names of the components that the professor added, by their keys: the pages
        name the ones of the catalog in the language of the user """
        return { component.key(): component.name for component in self.components
            if component.kind in ADDED_KINDS }

    def walk(self, depth: int = 0):
        """ Yield the schemes of the tree of the scheme, each one once, in the order of the pages:
        the scheme, and then the tree of the breakdown of each of its components, as (scheme,
        depth), 0 for this one. The trees that changes check never nest more than MAX_DEPTH
        levels, so neither does the walk, also for a wrong one """
        seen = set()
        pending = [(self, depth)]
        while pending:
            scheme, level = pending.pop()
            if id(scheme) in seen:
                continue
            seen.add(id(scheme))
            yield scheme, level
            if level - depth < MAX_DEPTH:
                pending += [(component.breakdown, level + 1)
                    for component in reversed(scheme.components)
                    if component.kind == SCHEME and component.breakdown is not None]

    def task_components(self) -> list:
        """ Return the components of tasks of the tree of the scheme, in the order of the pages """
        return [component for scheme, _ in self.walk() for component in scheme.components
            if component.kind == TASKS]

    def task_total(self) -> int:
        """ Return the number of assessment tasks of the components that the professor added to
        the tree of the scheme """
        return sum(component.task_count for component in self.task_components())

    def concepts_component(self):
        """ Return the component of the concepts (AssessmentComponent), or None for a nested
        scheme """
        return next((component for component in self.components if component.kind == CONCEPTS),
            None)

    def graded_components(self) -> list:
        """ Return the components of the tree of the scheme that may have a rubric: the concepts,
        and the components of tasks, in the order of the pages """
        concepts = self.concepts_component()
        return ([concepts] if concepts else []) + self.task_components()

    def concepts_weight(self) -> int:
        """ Return the weight of the concepts in the grade """
        concepts = self.concepts_component()
        return concepts.weight if concepts else 0

    def values(self) -> dict:
        """ Return the fields of the scheme that the professor fills: its id, name, description,
        components (as AssessmentComponent.values()), and lock_minutes (not for a nested one),
        for the form of the scheme and the activity log """
        values = { 'scheme_id': self.id, 'name': self.name, 'description': self.description or '',
            'components': [component.values() for component in self.components] }
        if not self.nested:
            values['lock_minutes'] = self.lock_minutes
        return values

class AssessmentScheme(SchemeTree, TeamItem, db.Model):
    """ The assessment scheme of a section: its components (AssessmentComponent), and the minutes
    that close the assessments of its concepts, or a nested scheme, the breakdown of a component of
    another one, with only components of tasks and of schemes """
    __tablename__ = 'assessment_schemes'
    __table_args__ = (
        db.CheckConstraint("name <> ''", name='assessment_schemes_name_check'),
        db.CheckConstraint(f'lock_minutes BETWEEN {MIN_LOCK_MINUTES} AND {MAX_LOCK_MINUTES}',
            name='assessment_schemes_lock_minutes_check'),
        owner_check('assessment_schemes'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # Its name, unique without regard to case, so other sections choose it, or None for a scheme
    # that only its section uses; and what it assesses, or empty
    name = db.Column(db.String(MAX_NAME_LENGTH))
    description = db.Column(db.String(MAX_DESCRIPTION_LENGTH), nullable=False, server_default='')
    # Whether it breaks down a component of another scheme, instead of being the scheme of a
    # section
    nested = db.Column(db.Boolean, nullable=False, server_default='false')
    # The section that made it, the only one that changes it, or None for a scheme of a team, or
    # after the section is deleted, while others use the scheme (remove_unused() of
    # courses/scheme_tree.py). The key is added after both tables, which point to each other
    owner_section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id',
        ondelete='SET NULL', use_alter=True))
    # Minutes without changes that close an assessment of a concept
    lock_minutes = db.Column(db.SmallInteger, nullable=False,
        server_default=str(DEFAULT_LOCK_MINUTES))
    components = db.relationship('AssessmentComponent', order_by='AssessmentComponent.position',
        foreign_keys='AssessmentComponent.scheme_id', cascade='all, delete-orphan',
        passive_deletes=True)
    # Written after the section that owns it, since they point to each other
    owner_section = db.relationship('CourseSection', foreign_keys=[owner_section_id],
        post_update=True)

    def __init__(self, weights: tuple = COMPONENT_WEIGHTS, **kwargs):
        """ A scheme with the components of the catalog with the given weights ((kind, weight),
        ...), the concepts assessed with the rubric of VygOJ, and the default minutes, which the
        given values replace. A nested scheme has no components of the catalog """
        super().__init__(**{ 'lock_minutes': DEFAULT_LOCK_MINUTES, 'description': '', **kwargs })
        if 'components' not in kwargs:
            self.components = [] if self.nested else [AssessmentComponent(position=position,
                kind=kind, weight=weight) for position, (kind, weight) in enumerate(weights)]

    def weigh_catalog(self, weights: tuple) -> None:
        """ Give the components of the catalog the weights ((kind, weight), ...) if nothing in the
        scheme weighs yet, e.g. when its section gets its first repo """
        if not any(component.weight for component in self.components):
            weights = dict(weights)
            for component in self.components:
                component.weight = weights.get(component.kind, 0)

    def update(self, values: dict) -> None:
        """ Change the scheme to the given values, as values() gives them, already checked, with
        the breakdown of each component of a scheme (an AssessmentScheme) in place of its id: the
        name and description, if values has them, the components in their order, keeping the rows
        of the ones that it has (the components of the catalog by their kind, the other ones by
        their component_id), so the grades that point to them stay, and the lock minutes, if
        values has them """
        for field in ('name', 'description', 'lock_minutes'):
            if field in values:
                setattr(self, field, values[field])
        catalog = { component.kind: component for component in self.components
            if component.kind not in ADDED_KINDS }
        added = { component.id: component for component in self.components
            if component.kind in ADDED_KINDS }
        components = []
        for position, row in enumerate(values['components']):
            kind = row['kind']
            old = (added.pop(row['component_id'], None) if kind in ADDED_KINDS
                else catalog.pop(kind, None))
            component = old or AssessmentComponent(kind=kind)
            component.position = position
            component.update(row)
            components.append(component)
        self.components = components

# Names are unique without regard to case
db.Index('assessment_schemes_name_key', db.func.lower(AssessmentScheme.name), unique=True)

class AssessmentComponent(db.Model):
    """ A component of an assessment scheme: its kind (one of the catalog, tasks, or scheme), its
    weight in the grade, its description, and, for a component of tasks, its name, its number of
    assessment tasks, and how many of them count, the best ones of each student, or, for a
    component of a scheme, its name and its breakdown, a nested scheme """
    __tablename__ = 'assessment_components'
    __table_args__ = (
        # Deferred, so the components of a scheme may change their positions in a transaction
        db.UniqueConstraint('scheme_id', 'position', name='assessment_components_position_key',
            deferrable=True, initially='DEFERRED'),
        db.CheckConstraint(f'position BETWEEN 0 AND {MAX_COMPONENTS - 1}',
            name='assessment_components_position_check'),
        db.CheckConstraint(f'weight BETWEEN 0 AND {TOTAL_WEIGHT}',
            name='assessment_components_weight_check'),
        # The components of the catalog are the first ones of the scheme of a section, in the
        # order of CATALOG_KINDS; the other ones have a name, and a number of tasks or a breakdown
        db.CheckConstraint(f"kind = '{TASKS}' AND name IS NOT NULL AND task_count IS NOT NULL AND"
            f" breakdown_id IS NULL OR kind = '{SCHEME}' AND name IS NOT NULL AND task_count IS"
            ' NULL AND counted IS NULL AND breakdown_id IS NOT NULL OR name IS NULL AND task_count'
            ' IS NULL AND counted IS NULL AND breakdown_id IS NULL AND ('
            + ' OR '.join(f"kind = '{kind}' AND position = {position}"
                for position, kind in enumerate(CATALOG_KINDS)) + ')',
            name='assessment_components_kind_check'),
        # A component without tasks weighs nothing, and the best tasks that count are some of them
        db.CheckConstraint(f'task_count BETWEEN 0 AND {MAX_TASKS} AND (task_count > 0 OR'
            ' weight = 0)', name='assessment_components_task_count_check'),
        db.CheckConstraint('counted BETWEEN 1 AND task_count',
            name='assessment_components_counted_check'),
        # Only the tasks of a component of tasks and the concepts take a rubric
        db.CheckConstraint('rubric_id IS NULL OR kind IN ('
            + ', '.join(f"'{kind}'" for kind in RUBRIC_KINDS) + ')',
            name='assessment_components_rubric_check'),
        # Only the tasks of a component of tasks take a scale, and not with a rubric
        db.CheckConstraint(f"scale_id IS NULL OR kind = '{TASKS}' AND rubric_id IS NULL",
            name='assessment_components_scale_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    scheme_id = db.Column(db.Integer, db.ForeignKey('assessment_schemes.id', ondelete='CASCADE'),
        nullable=False)
    # Its place in the pages, from 0
    position = db.Column(db.SmallInteger, nullable=False)
    # One of COMPONENT_KINDS
    kind = db.Column(db.String(16), nullable=False)
    # Integer percentage of the grade
    weight = db.Column(db.SmallInteger, nullable=False)
    # What it assesses, for the professor and the students, or empty
    description = db.Column(db.String(MAX_DESCRIPTION_LENGTH), nullable=False, server_default='')
    # A component of tasks: its name (e.g. Quizzes), its number of assessment tasks, and how many
    # of them count, the best ones of each student (None: all of them). None for the catalog
    name = db.Column(db.String(MAX_NAME_LENGTH))
    task_count = db.Column(db.SmallInteger)
    counted = db.Column(db.SmallInteger)
    # A component of a scheme: the nested scheme that breaks it down, which is not deleted while a
    # component uses it
    breakdown_id = db.Column(db.Integer, db.ForeignKey('assessment_schemes.id'), index=True)
    breakdown = db.relationship('AssessmentScheme', foreign_keys=[breakdown_id])
    # A component of tasks: the rubric that grades each task (courses/rubric.py), which is not
    # deleted while a component uses it, or None for a score from 0 to 100, its direct grade. The
    # concepts: the rubric that assesses each one, or None for the one of VygOJ (concepts_rubric())
    rubric_id = db.Column(db.Integer, db.ForeignKey('rubrics.id'), index=True)
    rubric = db.relationship('Rubric')
    # A component of tasks: the scale whose levels grade each task, as a rubric of one criterion,
    # which is not deleted while a component uses it, or None
    scale_id = db.Column(db.Integer, db.ForeignKey('scales.id'), index=True)
    scale = db.relationship('Scale')
    # Whether all the sections of the team that shares the scheme have the breakdown of the
    # component, or else each one may have its own (courses/section_breakdown.py). False only for
    # the ones that the coordinator adds to the scheme of the sections
    in_team = db.Column(db.Boolean, nullable=False, default=True, server_default='true')

    def key(self) -> str:
        """ Return the key of the component in the grades of the pages: the kind of a component of
        the catalog, or the kind and the position of a component that the professor added, e.g.
        tasks2 """
        return f'{self.kind}{self.position}' if self.kind in ADDED_KINDS else self.kind

    def number(self, has_catalog: bool = True) -> int:
        """ Return the number of the component in the tables of its scheme: its position from 1,
        without counting the components of the catalog in a section without a repo, which does not
        show them """
        return self.position + 1 - (0 if has_catalog else len(CATALOG_KINDS))

    def task_total(self) -> int | None:
        """ Return the number of assessment tasks of a component that the professor added: its
        number of tasks, or the ones of the tree of its breakdown. None for the catalog """
        if self.kind == SCHEME:
            return self.breakdown.task_total() if self.breakdown else 0
        return self.task_count

    def values(self) -> dict:
        """ Return the fields of the component (COMPONENT_FIELDS), for the form of the scheme and
        the activity log """
        return { 'component_id': self.id, 'kind': self.kind, 'task_count': self.task_count,
            'counted': self.counted, 'name': self.name, 'description': self.description or '',
            'weight': self.weight, 'breakdown_id': self.breakdown_id,
            'rubric_id': self.rubric_id, 'scale_id': self.scale_id,
            'in_team': self.in_team is not False }

    def update(self, values: dict) -> None:
        """ Change the component to the given values (COMPONENT_FIELDS but its id, with the
        breakdown scheme, the rubric, and the scale in place of their ids), already checked: a
        component of the catalog takes only its weight and description, and the concepts also
        their rubric, if values has it, and one that the professor added may change its kind. It
        is in the team unless values tells that it is not """
        self.weight = values['weight']
        self.description = values['description']
        if self.kind == CONCEPTS and 'rubric' in values:
            self.rubric = values['rubric']
        if self.kind in ADDED_KINDS:
            self.kind = values['kind']
            self.name = values['name']
            self.in_team = values.get('in_team', True)
            scheme = self.kind == SCHEME
            self.task_count = None if scheme else values['task_count']
            self.counted = None if scheme else values['counted']
            self.breakdown = values['breakdown'] if scheme else None
            self.rubric = None if scheme else values.get('rubric')
            self.scale = None if scheme else values.get('scale')
