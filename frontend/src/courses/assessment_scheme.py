""" The assessment scheme of a section (#228, #229): how its professor grades its students, chosen
in the Assessment tab of the page of the section (courses/assessment_form.py). Its components
weigh the grade of a student in the section (courses/section_grade.py): the two of the catalog of
the course, always the first ones, the progress in its activities and the grade of the concepts of
its concept map, and the ones that the professor adds, each one a number of assessment tasks (e.g.
14 quizzes) of which the best ones of each student may count, graded with a score each, with a
scale of levels, or with a rubric (courses/rubric.py), or a nested scheme that breaks it down
(e.g. Projects in Project 1, 40%, and Project 2, 60%), whose components share its weight. Its
scale assesses the concepts (AssessmentScale of courses/concept_assessment.py): the points of each
level, the weights of the dimensions, and the minutes without changes that close an assessment.
Grades and achievements are computed from the scheme each time a page shows them, so a change
applies at once to every section that uses it, also to the assessments recorded before it.

Each new section has a scheme of its own, which it owns: only its page changes it. A scheme with a
name may be used by other sections of the courses of its professor, as their scheme or as the
breakdown of a component, and the grades of the assessment tasks point to the rows of its
components, which are changed in place, never made again. A nested scheme has no components of
the catalog nor scale, and schemes nest at most MAX_DEPTH levels below the one of a section,
without cycles (courses/scheme_tree.py). See "Assessment schemes" in design/readme.adoc """

from db import db
from courses.concept_assessment import DEFAULT_SCALE, DIMENSIONS, LEVELS, AssessmentScale
from courses.section_grade import COMPONENT_WEIGHTS

# Kinds of the components of the catalog of the course, the first ones of every scheme, in this
# order: the progress in the activities and the grade of the concepts
CATALOG_KINDS = ('activities', 'concepts')
# Kinds of the components that the professor adds: a number of assessment tasks, and a nested
# scheme, their breakdown
TASKS = 'tasks'
SCHEME = 'scheme'
ADDED_KINDS = (TASKS, SCHEME)
COMPONENT_KINDS = (*CATALOG_KINDS, *ADDED_KINDS)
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
# Weights are integer percentages: the ones of the components, and the ones of the dimensions, sum
# TOTAL_WEIGHT
TOTAL_WEIGHT = 100
# Most points of a level, and the range of the minutes without changes that close an assessment
MAX_LEVEL_POINTS = 100
MIN_LOCK_MINUTES, MAX_LOCK_MINUTES = 1, 24 * 60
# Fields of the scale of the concepts that the professor fills, as the form of the scheme and the
# activity log name them: the weight of each dimension, the points of each level, and the lock
DIMENSION_FIELDS = tuple(f'{dimension}_weight' for dimension in DIMENSIONS)
LEVEL_FIELDS = tuple(f'level{level}_points' for level in LEVELS)
RUBRIC_FIELDS = DIMENSION_FIELDS + LEVEL_FIELDS
SCALE_FIELDS = RUBRIC_FIELDS + ('lock_minutes',)
# Fields of a component, as the form of the scheme and the activity log name them
COMPONENT_FIELDS = ('component_id', 'kind', 'task_count', 'counted', 'name', 'description',
    'weight', 'breakdown_id', 'rubric_id', 'scale_id')

class AssessmentScheme(db.Model):
    """ The assessment scheme of a section: the scale of the assessments of its concepts, and its
    components (AssessmentComponent), or a nested scheme, the breakdown of a component of another
    one, with only components of tasks and of schemes """
    __tablename__ = 'assessment_schemes'
    __table_args__ = (
        db.CheckConstraint("name <> ''", name='assessment_schemes_name_check'),
        db.CheckConstraint(f'cardinality(level_points) = {len(LEVELS)} AND 0 <= ALL (level_points)'
            f' AND {MAX_LEVEL_POINTS} >= ALL (level_points)',
            name='assessment_schemes_level_points_check'),
        *(db.CheckConstraint(f'{field} BETWEEN 0 AND {TOTAL_WEIGHT}',
            name=f'assessment_schemes_{field}_check') for field in DIMENSION_FIELDS),
        db.CheckConstraint(f'lock_minutes BETWEEN {MIN_LOCK_MINUTES} AND {MAX_LOCK_MINUTES}',
            name='assessment_schemes_lock_minutes_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # The course of the section that made it. Deleting the course (its repo or its user) deletes
    # its schemes, as its sections: the other courses that use them are of the same professor
    course_id = db.Column(db.Integer, db.ForeignKey('repo_courses.id', ondelete='CASCADE'),
        nullable=False)
    # Its name, unique without regard to case, so other sections choose it, or None for a scheme
    # that only its section uses; and what it assesses, or empty
    name = db.Column(db.String(MAX_NAME_LENGTH))
    description = db.Column(db.String(MAX_DESCRIPTION_LENGTH), nullable=False, server_default='')
    # Whether it breaks down a component of another scheme, instead of being the scheme of a
    # section
    nested = db.Column(db.Boolean, nullable=False, server_default='false')
    # The section that made it, the only one that changes it, or None after it is deleted. The
    # key is added after both tables, which point to each other
    owner_section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id',
        ondelete='SET NULL', use_alter=True))
    # The points of each level of LEVELS, in order: an achievement is the fraction of the points of
    # the top level
    level_points = db.Column(db.ARRAY(db.SmallInteger), nullable=False,
        server_default='{0,1,2,3}')
    # The weight of each dimension of DIMENSIONS in the achievement of a concept
    explains_weight = db.Column(db.SmallInteger, nullable=False, server_default='30')
    applies_weight = db.Column(db.SmallInteger, nullable=False, server_default='40')
    transfers_weight = db.Column(db.SmallInteger, nullable=False, server_default='30')
    # Minutes without changes that close an assessment
    lock_minutes = db.Column(db.SmallInteger, nullable=False, server_default='120')
    components = db.relationship('AssessmentComponent', order_by='AssessmentComponent.position',
        foreign_keys='AssessmentComponent.scheme_id', cascade='all, delete-orphan',
        passive_deletes=True)
    # Written after the section that owns it, since they point to each other
    owner_section = db.relationship('CourseSection', foreign_keys=[owner_section_id],
        post_update=True)

    def __init__(self, weights: tuple = COMPONENT_WEIGHTS, **kwargs):
        """ A scheme with the defaults of DEFAULT_SCALE and the components of the catalog with the
        given weights ((kind, weight), ...), which the given values replace. A nested scheme has
        no components of the catalog """
        defaults = { 'level_points': list(DEFAULT_SCALE.level_points),
            'lock_minutes': DEFAULT_SCALE.lock_minutes, 'description': '',
            **{ f'{dimension}_weight': weight
                for dimension, weight in DEFAULT_SCALE.dimension_weights } }
        super().__init__(**{ **defaults, **kwargs })
        if 'components' not in kwargs:
            self.components = [] if self.nested else [AssessmentComponent(position=position,
                kind=kind, weight=weight) for position, (kind, weight) in enumerate(weights)]

    @staticmethod
    def of_section(section) -> 'AssessmentScheme':
        """ Return the scheme of the section (CourseSection), or else a scheme with the defaults,
        which is not stored: the professor and administrators see a course without section """
        return section.assessment_scheme if section else AssessmentScheme()

    def scale(self) -> AssessmentScale:
        """ Return the scale of the assessments of the concepts of the section """
        return AssessmentScale(level_points=tuple(self.level_points),
            dimension_weights=tuple((dimension, getattr(self, f'{dimension}_weight'))
                for dimension in DIMENSIONS),
            lock_minutes=self.lock_minutes)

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

    def concepts_weight(self) -> int:
        """ Return the weight of the concepts in the grade """
        return next((component.weight for component in self.components
            if component.kind == 'concepts'), 0)

    def values(self) -> dict:
        """ Return the fields of the scheme that the professor fills: its id, name, description,
        components (as AssessmentComponent.values()), and SCALE_FIELDS (not for a nested one), for
        the form of the scheme and the activity log """
        values = { 'scheme_id': self.id, 'name': self.name, 'description': self.description or '',
            'components': [component.values() for component in self.components] }
        if not self.nested:
            values.update({ **{ field: getattr(self, field) for field in DIMENSION_FIELDS },
                **dict(zip(LEVEL_FIELDS, self.level_points)), 'lock_minutes': self.lock_minutes })
        return values

    def update(self, values: dict) -> None:
        """ Change the scheme to the given values, as values() gives them, already checked, with
        the breakdown of each component of a scheme (an AssessmentScheme) in place of its id: the
        name and description, if values has them, the components in their order, keeping the rows
        of the ones that it has (the components of the catalog by their kind, the other ones by
        their component_id), so the grades that point to them stay, and the fields of the scale
        that values has """
        for field in ('name', 'description'):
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
        for field in DIMENSION_FIELDS + ('lock_minutes',):
            if field in values:
                setattr(self, field, values[field])
        if all(field in values for field in LEVEL_FIELDS):
            self.level_points = [values[field] for field in LEVEL_FIELDS]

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
        # Only the tasks of a component of tasks take a rubric
        db.CheckConstraint(f"rubric_id IS NULL OR kind = '{TASKS}'",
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
    # deleted while a component uses it, or None for a score from 0 to 100, its direct grade
    rubric_id = db.Column(db.Integer, db.ForeignKey('rubrics.id'), index=True)
    rubric = db.relationship('Rubric')
    # A component of tasks: the scale whose levels grade each task, as a rubric of one criterion,
    # which is not deleted while a component uses it, or None
    scale_id = db.Column(db.Integer, db.ForeignKey('scales.id'), index=True)
    scale = db.relationship('Scale')

    def key(self) -> str:
        """ Return the key of the component in the grades of the pages: the kind of a component of
        the catalog, or the kind and the position of a component that the professor added, e.g.
        tasks2 """
        return f'{self.kind}{self.position}' if self.kind in ADDED_KINDS else self.kind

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
            'rubric_id': self.rubric_id, 'scale_id': self.scale_id }

    def update(self, values: dict) -> None:
        """ Change the component to the given values (COMPONENT_FIELDS but its id, with the
        breakdown scheme, the rubric, and the scale in place of their ids), already checked: a
        component of
        the catalog takes only its weight and description, and one that the professor added may
        change its kind """
        self.weight = values['weight']
        self.description = values['description']
        if self.kind in ADDED_KINDS:
            self.kind = values['kind']
            self.name = values['name']
            scheme = self.kind == SCHEME
            self.task_count = None if scheme else values['task_count']
            self.counted = None if scheme else values['counted']
            self.breakdown = values['breakdown'] if scheme else None
            self.rubric = None if scheme else values.get('rubric')
            self.scale = None if scheme else values.get('scale')
