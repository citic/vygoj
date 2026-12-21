""" The assessment of the concepts of the students of a section by its professor, with dynamic
assessment (#228). In an interview, the professor records the level of a student in each dimension
of a concept of the concept map of the course (DIMENSIONS: explains, applies, and transfers), by the
help that the student needed (LEVELS, from 0, does not achieve it yet, to 3, achieves it without
help), and notes for the student and for the professor. Each assessment of a concept has its date,
and the history keeps them: the professor opens a new one, which starts empty and stays open while
they change it, and closes after the minutes without changes of the scale (AssessmentScale) of the
assessment scheme of the section.

The achievement of a concept weighs the fractions of the top level of the last level that the
professor recorded in each dimension, also in an earlier assessment, by the weights of the
dimensions: a student may have forgotten what they knew, so the last one counts, not the highest.
A concept without levels has no achievement, and the grade of the concepts of a student weighs the
achievements of every concept of the map by their weight, with 0 for the ones without levels. See
"Assessment of concepts" in design/readme.adoc """

import dataclasses
import datetime
import decimal

from db import db
from courses.concept_map import ConceptMap
from courses.material_points import grade_level

# Dimensions of a concept that the professor assesses, in the order of the page: the student
# explains it, applies it, and transfers it to a new situation
DIMENSIONS = ('explains', 'applies', 'transfers')
# Levels of a dimension, by the help that the student needed: does not achieve it yet (0), achieves
# it with much help (1), with little help (2), and without help (3)
LEVELS = (0, 1, 2, 3)
# Most characters of each note of an assessment
MAX_NOTES_LENGTH = 4000
# Fields of an assessment that the professor changes: the levels of its dimensions and its notes
NOTE_FIELDS = ('student_notes', 'professor_notes')
ASSESSMENT_FIELDS = DIMENSIONS + NOTE_FIELDS

@dataclasses.dataclass(frozen=True)
class AssessmentScale:
    """ The points of each level (by its position in LEVELS), the weight of each dimension, and
    the minutes without changes that close an assessment, which the assessment scheme of each
    section chooses (courses/assessment_scheme.py). These are the defaults of a new scheme """
    level_points: tuple = (0, 1, 2, 3)
    dimension_weights: tuple = (('explains', 30), ('applies', 40), ('transfers', 30))
    lock_minutes: int = 120

    def fraction(self, level: int) -> float:
        """ Return the points of the level as a fraction of the points of the top level """
        top = max(self.level_points)
        return self.level_points[level] / top if top > 0 else 0.0

    def weights(self) -> dict:
        """ Return the weight of each dimension as a fraction of the sum of the weights """
        total = sum(weight for _, weight in self.dimension_weights)
        return { dimension: weight / total if total > 0 else 0.0
            for dimension, weight in self.dimension_weights }

DEFAULT_SCALE = AssessmentScale()

def now() -> datetime.datetime:
    """ Return the time of now in UTC, the time of the changes of the assessments """
    return datetime.datetime.now(datetime.timezone.utc)

class ConceptAssessment(db.Model):
    """ An assessment of a concept of a student of a section by its professor: the levels that the
    student reached in its dimensions, empty until the professor records them, and the notes for
    the student and for the professor """
    __tablename__ = 'concept_assessments'
    __table_args__ = (
        # The assessments of a student in a section, by concept and in the order of their dates
        db.Index(None, 'user_id', 'course', 'section_code', 'concept_code', 'created'),
        # The ones of the students of a section, for its table of concepts
        db.Index(None, 'course', 'section_code'),
        *(db.CheckConstraint(f'{dimension} BETWEEN {LEVELS[0]} AND {LEVELS[-1]}',
            name=f'concept_assessments_{dimension}_check') for dimension in DIMENSIONS),
    )
    id = db.Column(db.Integer, primary_key=True)
    # The student. Deleting the user deletes their assessments
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    # Name of the course, as in the catalog, e.g. 'CI0112', and the code of the section of the
    # student, as their grades (Progress), so a student who repeats the course starts again
    course = db.Column(db.String(64), nullable=False)
    section_code = db.Column(db.String(10), nullable=False)
    # Code of the concept in the concept map of the course (courses/concept_map.py)
    concept_code = db.Column(db.String(64), nullable=False)
    # When the professor opened it, its date, and when they changed it last, which tells whether
    # it is still open (is_open())
    created = db.Column(db.DateTime(timezone=True), nullable=False)
    updated = db.Column(db.DateTime(timezone=True), nullable=False)
    # Levels of the dimensions, positions of LEVELS, or None while the professor has not recorded
    # them
    explains = db.Column(db.SmallInteger)
    applies = db.Column(db.SmallInteger)
    transfers = db.Column(db.SmallInteger)
    # Notes for the student, who will read them, and for the professor, who only reads them
    student_notes = db.Column(db.String(MAX_NOTES_LENGTH), nullable=False, default='')
    professor_notes = db.Column(db.String(MAX_NOTES_LENGTH), nullable=False, default='')

    @staticmethod
    def of_student(user_id: int, course: str, section_code: str) -> dict:
        """ Return the assessments of the user in the given course, in the section of the given
        code, as {concept code: ConceptRecord} """
        return ConceptAssessment.of_users(course, section_code, [user_id]).get(user_id, {})

    @staticmethod
    def of_users(course: str, section_code: str, user_ids: list) -> dict:
        """ Return the assessments of the given users in the given course, in the section of the
        given code, as {user id: {concept code: ConceptRecord}}. Users without assessments are not
        in it. The professor of a section sees them (section_progress.py) """
        if not user_ids:
            return {}
        rows = db.session.scalars(db.select(ConceptAssessment).filter(
            ConceptAssessment.course == course, ConceptAssessment.section_code == section_code,
            ConceptAssessment.user_id.in_(user_ids)).order_by(ConceptAssessment.created,
            ConceptAssessment.id))
        records = {}
        for assessment in rows:
            concepts = records.setdefault(assessment.user_id, {})
            concepts.setdefault(assessment.concept_code, ConceptRecord()).assessments.append(
                assessment)
        return records

    @staticmethod
    def start(user_id: int, course: str, section_code: str,
            concept_code: str) -> 'ConceptAssessment':
        """ Return a new empty assessment of the concept of the student, added to the session """
        time = now()
        assessment = ConceptAssessment(user_id=user_id, course=course, section_code=section_code,
            concept_code=concept_code, created=time, updated=time, student_notes='',
            professor_notes='')
        db.session.add(assessment)
        return assessment

    def is_open(self, scale: AssessmentScale = DEFAULT_SCALE) -> bool:
        """ True if the professor may still change the assessment: they changed it less than the
        minutes of the scale ago """
        return self.seconds_left(scale) > 0

    def seconds_left(self, scale: AssessmentScale = DEFAULT_SCALE) -> float:
        """ Return the seconds until the assessment closes, the minutes of the scale after its last
        change: 0 or less when it closed """
        closing = self.updated + datetime.timedelta(minutes=scale.lock_minutes)
        return (closing - now()).total_seconds()

    def level(self, dimension: str) -> int | None:
        """ Return the level of the dimension, or None if the professor has not recorded it """
        return getattr(self, dimension)

    def change(self, fields: dict) -> list:
        """ Change the fields of the assessment (checked by check_fields()), and return the names
        of the ones that changed. Its time of change is now if any changed """
        changed = [field for field, value in fields.items() if getattr(self, field) != value]
        for field in changed:
            setattr(self, field, fields[field])
        if changed:
            self.updated = now()
        return changed

@dataclasses.dataclass
class ConceptRecord:
    """ The assessments of a concept of a student, in the order of their dates """
    assessments: list = dataclasses.field(default_factory=list)

    def latest(self) -> ConceptAssessment | None:
        """ Return the last assessment, or None if the concept has none """
        return self.assessments[-1] if self.assessments else None

    def last_levels(self) -> dict:
        """ Return the last level that the professor recorded in each dimension, and its
        assessment, as {dimension: (level, assessment)}, without the dimensions never recorded """
        levels = {}
        for assessment in self.assessments:
            for dimension in DIMENSIONS:
                if assessment.level(dimension) is not None:
                    levels[dimension] = (assessment.level(dimension), assessment)
        return levels

    def fractions(self, scale: AssessmentScale = DEFAULT_SCALE) -> dict:
        """ Return the fraction of the top level of the last level of each dimension, or None for
        the dimensions never recorded """
        levels = self.last_levels()
        return { dimension: scale.fraction(levels[dimension][0]) if dimension in levels else None
            for dimension in DIMENSIONS }

    def achievement(self, scale: AssessmentScale = DEFAULT_SCALE) -> float | None:
        """ Return the achievement of the concept, a percentage: the fractions of the dimensions
        weighed by their weights, with 0 for a dimension never recorded, or None if no dimension
        has a level """
        fractions = self.fractions(scale)
        if all(fraction is None for fraction in fractions.values()):
            return None
        weights = scale.weights()
        return 100 * sum(weights[dimension] * (fraction or 0)
            for dimension, fraction in fractions.items())

def check_fields(body) -> dict:
    """ Return the fields of an assessment in the JSON body of a request (unchecked), an object
    with some of ASSESSMENT_FIELDS: the levels of the dimensions, positions of LEVELS, or None to
    clear them, and the notes, texts of up to MAX_NOTES_LENGTH characters. Raise ValueError if it
    is not such an object, or it has none """
    if not isinstance(body, dict) or not body or not set(body) <= set(ASSESSMENT_FIELDS):
        raise ValueError('not fields of an assessment')
    for field, value in body.items():
        if field in DIMENSIONS:
            if value is not None and (not isinstance(value, int) or isinstance(value, bool)
                    or value not in LEVELS):
                raise ValueError(f'invalid level of {field}')
        # PostgreSQL does not keep the NUL character in texts
        elif not isinstance(value, str) or len(value) > MAX_NOTES_LENGTH or '\0' in value:
            raise ValueError(f'invalid {field}')
    return dict(body)

def concepts_grade(concept_map: ConceptMap, records: dict,
        scale: AssessmentScale = DEFAULT_SCALE) -> dict | None:
    """ Return the grade of the concepts of a student with the given records ({concept code:
    ConceptRecord}): the achievement of every concept of the map, and the fraction of each
    dimension, weighed by the weight of the concepts, as percentages, with 0 for the concepts and
    dimensions without levels, as {'achievement': ..., dimension: ...}; or None if the weights of
    the concepts of the map do not sum more than 0 """
    concepts = [concept for concept in concept_map.concepts.values() if concept.weight > 0]
    total = sum(concept.weight for concept in concepts)
    if total <= 0:
        return None
    grade = dict.fromkeys(('achievement',) + DIMENSIONS, 0.0)
    for concept in concepts:
        record = records.get(concept.code)
        if record is None:
            continue
        share = concept.weight / total
        grade['achievement'] += share * (record.achievement(scale) or 0)
        for dimension, fraction in record.fractions(scale).items():
            grade[dimension] += share * 100 * (fraction or 0)
    return grade

def grade_text(grade: float | None, decimals: int = 0) -> str:
    """ Return the text of a percentage rounded half up to the decimals, as gradeText() of
    static/js/progress.js, or an empty text for None """
    if grade is None:
        return ''
    exponent = decimal.Decimal(1).scaleb(-decimals)
    return str(decimal.Decimal(repr(grade)).quantize(exponent, decimal.ROUND_HALF_UP))

def grade_view(grade: float | None, decimals: int = 0, attempted: bool = True) -> dict:
    """ Return a percentage for the pages: its text rounded to the decimals and its level, whose
    color they show it in (empty without a grade, UNATTEMPTED if nothing was assessed) """
    return { 'text': grade_text(grade, decimals),
        'level': grade_level(grade, attempted) if grade is not None else '' }
