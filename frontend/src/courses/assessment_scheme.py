""" The assessment scheme of a section (#228, #229): how its professor grades its students, chosen
in the Assessment tab of the settings of the section (courses/assessment_controller.py). Its
components weigh the grade of a student in the section (courses/section_grade.py): the two of the
catalog of the course, always the first ones, the progress in its activities and the grade of the
concepts of its concept map, and the ones that the professor adds, each one a number of assessment
tasks (e.g. 14 quizzes) of which the best ones of each student may count. Its scale assesses the
concepts (AssessmentScale of courses/concept_assessment.py): the points of each level, the weights
of the dimensions, and the minutes without changes that close an assessment. Grades and
achievements are computed from the scheme each time a page shows them, so a change applies at once
to the whole section, also to the assessments recorded before it.

Each section has its own scheme, which belongs to its course: the sections of a group of professors
(#176) will share one, and the grades of the assessment tasks will point to the rows of their
components, which are changed in place, never made again. See "Assessment schemes" in
design/readme.adoc """

from db import db
from courses.concept_assessment import DEFAULT_SCALE, DIMENSIONS, LEVELS, AssessmentScale
from courses.section_grade import COMPONENT_WEIGHTS

# Kinds of the components of the catalog of the course, the first ones of every scheme, in this
# order: the progress in the activities and the grade of the concepts
CATALOG_KINDS = ('activities', 'concepts')
# Kind of the components that the professor adds: a number of assessment tasks
TASKS = 'tasks'
COMPONENT_KINDS = (*CATALOG_KINDS, TASKS)
# Most components of a scheme, and most assessment tasks of a component of tasks (the ones of the
# catalog have as many as the course)
MAX_COMPONENTS = 10
MAX_TASKS = 100
# Most characters of the name and of the description of a component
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
    'weight')

class AssessmentScheme(db.Model):
    """ The assessment scheme of a section: the scale of the assessments of its concepts, and its
    components (AssessmentComponent) """
    __tablename__ = 'assessment_schemes'
    __table_args__ = (
        db.CheckConstraint(f'cardinality(level_points) = {len(LEVELS)} AND 0 <= ALL (level_points)'
            f' AND {MAX_LEVEL_POINTS} >= ALL (level_points)',
            name='assessment_schemes_level_points_check'),
        *(db.CheckConstraint(f'{field} BETWEEN 0 AND {TOTAL_WEIGHT}',
            name=f'assessment_schemes_{field}_check') for field in DIMENSION_FIELDS),
        db.CheckConstraint(f'lock_minutes BETWEEN {MIN_LOCK_MINUTES} AND {MAX_LOCK_MINUTES}',
            name='assessment_schemes_lock_minutes_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # Deleting the course (its repo or its user) deletes its schemes, as its sections
    course_id = db.Column(db.Integer, db.ForeignKey('repo_courses.id', ondelete='CASCADE'),
        nullable=False)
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
        cascade='all, delete-orphan', passive_deletes=True)

    def __init__(self, weights: tuple = COMPONENT_WEIGHTS, **kwargs):
        """ A scheme with the defaults of DEFAULT_SCALE and the components of the catalog with the
        given weights ((kind, weight), ...), which the given values replace """
        defaults = { 'level_points': list(DEFAULT_SCALE.level_points),
            'lock_minutes': DEFAULT_SCALE.lock_minutes,
            **{ f'{dimension}_weight': weight
                for dimension, weight in DEFAULT_SCALE.dimension_weights } }
        super().__init__(**{ **defaults, **kwargs })
        if 'components' not in kwargs:
            self.components = [AssessmentComponent(position=position, kind=kind, weight=weight)
                for position, (kind, weight) in enumerate(weights)]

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
            if component.kind == TASKS }

    def concepts_weight(self) -> int:
        """ Return the weight of the concepts in the grade """
        return next((component.weight for component in self.components
            if component.kind == 'concepts'), 0)

    def values(self) -> dict:
        """ Return the fields of the scheme that the professor fills: its components (as
        AssessmentComponent.values()) and SCALE_FIELDS, for the form of the scheme and the activity
        log """
        return { 'components': [component.values() for component in self.components],
            **{ field: getattr(self, field) for field in DIMENSION_FIELDS },
            **dict(zip(LEVEL_FIELDS, self.level_points)),
            'lock_minutes': self.lock_minutes }

    def update(self, values: dict) -> None:
        """ Change the scheme to the given values, as values() gives them, already checked: the
        components in their order, keeping the rows of the ones that it has (the components of the
        catalog by their kind, the other ones by their component_id), so the grades that point to
        them stay, and the fields of the scale that values has """
        catalog = { component.kind: component for component in self.components
            if component.kind != TASKS }
        added = { component.id: component for component in self.components
            if component.kind == TASKS }
        components = []
        for position, row in enumerate(values['components']):
            kind = row['kind']
            old = catalog.pop(kind, None) if kind != TASKS else added.pop(row['component_id'], None)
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

class AssessmentComponent(db.Model):
    """ A component of an assessment scheme: its kind (one of the catalog, or tasks), its weight in
    the grade, its description, and, for a component of tasks, its name, its number of assessment
    tasks, and how many of them count, the best ones of each student """
    __tablename__ = 'assessment_components'
    __table_args__ = (
        # Deferred, so the components of a scheme may change their positions in a transaction
        db.UniqueConstraint('scheme_id', 'position', name='assessment_components_position_key',
            deferrable=True, initially='DEFERRED'),
        db.CheckConstraint(f'position BETWEEN 0 AND {MAX_COMPONENTS - 1}',
            name='assessment_components_position_check'),
        db.CheckConstraint(f'weight BETWEEN 0 AND {TOTAL_WEIGHT}',
            name='assessment_components_weight_check'),
        # The components of the catalog are the first ones, in the order of CATALOG_KINDS, and
        # only the components of tasks have a name and a number of tasks
        db.CheckConstraint(f"kind = '{TASKS}' AND position >= {len(CATALOG_KINDS)} AND name IS NOT"
            ' NULL AND task_count IS NOT NULL OR name IS NULL AND task_count IS NULL AND counted IS'
            ' NULL AND (' + ' OR '.join(f"kind = '{kind}' AND position = {position}"
                for position, kind in enumerate(CATALOG_KINDS)) + ')',
            name='assessment_components_kind_check'),
        # A component without tasks weighs nothing, and the best tasks that count are some of them
        db.CheckConstraint(f'task_count BETWEEN 0 AND {MAX_TASKS} AND (task_count > 0 OR'
            ' weight = 0)', name='assessment_components_task_count_check'),
        db.CheckConstraint('counted BETWEEN 1 AND task_count',
            name='assessment_components_counted_check'),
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

    def key(self) -> str:
        """ Return the key of the component in the grades of the pages: the kind of a component of
        the catalog, or tasks and the position of a component of tasks, e.g. tasks2 """
        return f'{TASKS}{self.position}' if self.kind == TASKS else self.kind

    def values(self) -> dict:
        """ Return the fields of the component (COMPONENT_FIELDS), for the form of the scheme and
        the activity log """
        return { 'component_id': self.id, 'kind': self.kind, 'task_count': self.task_count,
            'counted': self.counted, 'name': self.name, 'description': self.description or '',
            'weight': self.weight }

    def update(self, values: dict) -> None:
        """ Change the component to the given values (COMPONENT_FIELDS but its id and kind),
        already checked: a component of the catalog takes only its weight and description """
        self.weight = values['weight']
        self.description = values['description']
        if self.kind == TASKS:
            self.name = values['name']
            self.task_count = values['task_count']
            self.counted = values['counted']
