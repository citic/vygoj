""" The grading scheme of a section (#228): how its professor grades its students, chosen in the
form of the section (courses/section_controller.py). Its grading components weigh the grade of a
student in the section (courses/section_grade.py): the progress in the activities of the course
and the grade of the concepts of its concept map. Its scale assesses the concepts (AssessmentScale
of courses/concept_assessment.py): the points of each level, the weights of the dimensions, and
the minutes without changes that close an assessment. Grades and achievements are computed from
the scheme each time a page shows them, so a change applies at once to the whole section, also to
the assessments recorded before it.

Each section has its own scheme, which belongs to its course: the sections of a group of professors
(#176) will share one, and the grades of the components graded by hand (#225) will point to their
rows. See "Grading schemes" in design/readme.adoc """

from db import db
from courses.concept_assessment import DEFAULT_SCALE, DIMENSIONS, LEVELS, AssessmentScale
from courses.section_grade import COMPONENT_WEIGHTS

# Kinds of the grading components, in the order of the pages: the progress in the activities and
# the grade of the concepts. Components graded by hand will come later (#225)
COMPONENT_KINDS = ('activities', 'concepts')
# Most components of a scheme
MAX_COMPONENTS = 10
# Weights are integer percentages: the ones of the components, and the ones of the dimensions, sum
# TOTAL_WEIGHT
TOTAL_WEIGHT = 100
# Most points of a level, and the range of the minutes without changes that close an assessment
MAX_LEVEL_POINTS = 100
MIN_LOCK_MINUTES, MAX_LOCK_MINUTES = 1, 24 * 60
# Fields of a scheme that the professor fills, as the form of the section and the activity log name
# them: the weight of each component and of each dimension, the points of each level, and the lock
COMPONENT_FIELDS = tuple(f'{kind}_weight' for kind in COMPONENT_KINDS)
DIMENSION_FIELDS = tuple(f'{dimension}_weight' for dimension in DIMENSIONS)
LEVEL_FIELDS = tuple(f'level{level}_points' for level in LEVELS)
GRADING_FIELDS = COMPONENT_FIELDS + DIMENSION_FIELDS + LEVEL_FIELDS + ('lock_minutes',)

class GradingScheme(db.Model):
    """ The grading scheme of a section: the scale of the assessments of its concepts, and its
    grading components (GradingComponent) """
    __tablename__ = 'grading_schemes'
    __table_args__ = (
        db.CheckConstraint(f'cardinality(level_points) = {len(LEVELS)} AND 0 <= ALL (level_points)'
            f' AND {MAX_LEVEL_POINTS} >= ALL (level_points)',
            name='grading_schemes_level_points_check'),
        *(db.CheckConstraint(f'{field} BETWEEN 0 AND {TOTAL_WEIGHT}',
            name=f'grading_schemes_{field}_check') for field in DIMENSION_FIELDS),
        db.CheckConstraint(f'lock_minutes BETWEEN {MIN_LOCK_MINUTES} AND {MAX_LOCK_MINUTES}',
            name='grading_schemes_lock_minutes_check'),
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
    components = db.relationship('GradingComponent', order_by='GradingComponent.position',
        cascade='all, delete-orphan', passive_deletes=True)

    def __init__(self, **kwargs):
        """ A scheme with the defaults of DEFAULT_SCALE and COMPONENT_WEIGHTS, which the given
        values replace """
        defaults = { 'level_points': list(DEFAULT_SCALE.level_points),
            'lock_minutes': DEFAULT_SCALE.lock_minutes,
            **{ f'{dimension}_weight': weight
                for dimension, weight in DEFAULT_SCALE.dimension_weights } }
        super().__init__(**{ **defaults, **kwargs })
        if 'components' not in kwargs:
            self.set_weights(COMPONENT_WEIGHTS)

    @staticmethod
    def of_section(section) -> 'GradingScheme':
        """ Return the scheme of the section (CourseSection), or else a scheme with the defaults,
        which is not stored: the professor and administrators see a course without section """
        return section.grading_scheme if section else GradingScheme()

    def scale(self) -> AssessmentScale:
        """ Return the scale of the assessments of the concepts of the section """
        return AssessmentScale(level_points=tuple(self.level_points),
            dimension_weights=tuple((dimension, getattr(self, f'{dimension}_weight'))
                for dimension in DIMENSIONS),
            lock_minutes=self.lock_minutes)

    def component_weights(self) -> tuple:
        """ Return the weight of each component in the grade, as ((kind, weight), ...) in the
        order of the pages """
        return tuple((component.kind, component.weight) for component in self.components)

    def set_weights(self, weights) -> None:
        """ Make the components of the scheme the given ones, as ((kind, weight), ...) in their
        order, keeping the rows of the kinds that it has, so the grades that will point to them
        stay (#225) """
        old = { component.kind: component for component in self.components }
        components = []
        for position, (kind, weight) in enumerate(weights):
            component = old.pop(kind, None) or GradingComponent(kind=kind)
            component.position, component.weight = position, weight
            components.append(component)
        self.components = components

    def values(self) -> dict:
        """ Return the fields of the scheme that the professor fills (GRADING_FIELDS), for the
        form of the section and the activity log """
        weights = dict(self.component_weights())
        return { **{ field: weights.get(kind, 0)
                for field, kind in zip(COMPONENT_FIELDS, COMPONENT_KINDS) },
            **{ field: getattr(self, field) for field in DIMENSION_FIELDS },
            **dict(zip(LEVEL_FIELDS, self.level_points)),
            'lock_minutes': self.lock_minutes }

    def update(self, values: dict) -> None:
        """ Change the scheme to the given values of GRADING_FIELDS, already checked """
        self.set_weights([(kind, values[field])
            for field, kind in zip(COMPONENT_FIELDS, COMPONENT_KINDS)])
        for field in DIMENSION_FIELDS:
            setattr(self, field, values[field])
        self.level_points = [values[field] for field in LEVEL_FIELDS]
        self.lock_minutes = values['lock_minutes']

class GradingComponent(db.Model):
    """ A grading component of a scheme: what it grades (its kind) and its weight in the grade """
    __tablename__ = 'grading_components'
    __table_args__ = (
        # Deferred, so the components of a scheme may change their positions in a transaction
        db.UniqueConstraint('scheme_id', 'position', name='grading_components_position_key',
            deferrable=True, initially='DEFERRED'),
        db.CheckConstraint(f'position BETWEEN 0 AND {MAX_COMPONENTS - 1}',
            name='grading_components_position_check'),
        db.CheckConstraint(f'weight BETWEEN 0 AND {TOTAL_WEIGHT}',
            name='grading_components_weight_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    scheme_id = db.Column(db.Integer, db.ForeignKey('grading_schemes.id', ondelete='CASCADE'),
        nullable=False)
    # Its place in the pages, from 0
    position = db.Column(db.SmallInteger, nullable=False)
    # One of COMPONENT_KINDS
    kind = db.Column(db.String(16), nullable=False)
    # Integer percentage of the grade
    weight = db.Column(db.SmallInteger, nullable=False)
