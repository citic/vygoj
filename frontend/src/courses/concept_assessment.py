""" The assessment of the concepts of the students of a section by its professor, with dynamic
assessment (#228). In an interview, the professor records the value of a student in each criterion
of the rubric of the concepts of the section (courses/rubric.py), which its assessment scheme
chooses (#229): by default the one of VygOJ, whose criteria (explains, applies, and transfers) take
a level by the help that the student needed, from 0, does not achieve it yet, to 3, achieves it
without help. The professor also writes notes for the student and for the professor. Each
assessment of a concept has its date, and the history keeps them: the professor opens a new one,
which starts empty and stays open while they change it, and closes after the minutes without
changes of the assessment scheme of the section (lock_minutes).

The achievement of a concept weighs the fractions of the last value that the professor recorded in
each criterion, also in an earlier assessment, by the weights of the criteria: a student may have
forgotten what they knew, so the last one counts, not the highest. A concept without values has no
achievement, and the grade of the concepts of a student weighs the achievements of every concept
of the map by their weight, with 0 for the ones without values. The rubric that assessed concepts
does not change anymore, so the values keep their meaning. See "Assessment of concepts" in
design/readme.adoc """

import dataclasses
import datetime
import decimal

from db import db
from courses.concept_map import ConceptMap
from courses.material_points import grade_level

# Most values of the criteria of a rubric in an assessment or in the grade of a task, and the
# highest one: MAX_CRITERIA and MAX_VALUE of courses/rubric.py, which imports this module
MAX_CRITERION_VALUES = 10
MAX_CRITERION_VALUE = 100
# Most characters of each note of an assessment
MAX_NOTES_LENGTH = 4000
# Fields of an assessment that the professor changes: the values of the criteria and its notes
NOTE_FIELDS = ('student_notes', 'professor_notes')
ASSESSMENT_FIELDS = ('criteria', *NOTE_FIELDS)

def now() -> datetime.datetime:
    """ Return the time of now in UTC, the time of the changes of the assessments """
    return datetime.datetime.now(datetime.timezone.utc)

class ConceptAssessment(db.Model):
    """ An assessment of a concept of a student of a section by its professor: the values of the
    student in the criteria of the rubric of the concepts, empty until the professor records them,
    and the notes for the student and for the professor """
    __tablename__ = 'concept_assessments'
    __table_args__ = (
        # The assessments of a student in a section, by concept and in the order of their dates
        db.Index(None, 'user_id', 'course', 'section_code', 'concept_code', 'created'),
        # The ones of the students of a section, for its table of concepts
        db.Index(None, 'course', 'section_code'),
        # As the ones of the grades of the tasks (an element without value is NULL)
        db.CheckConstraint(f'cardinality(criterion_values) BETWEEN 1 AND {MAX_CRITERION_VALUES}'
            f' AND 0 <= ALL (criterion_values) AND {MAX_CRITERION_VALUE} >= ALL'
            ' (criterion_values)', name='concept_assessments_criterion_values_check'),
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
    # The value of each criterion of the rubric of the concepts of the section, in their order (None
    # for a criterion without value), or None while no criterion has one
    criterion_values = db.Column(db.ARRAY(db.Float))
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
    def assessed_concepts(user_id: int, courses: list) -> list:
        """ Return the concepts of the courses of the given names that the user has assessments
        with values of, in any section, as (course, section code, concept code) """
        return db.session.execute(db.select(ConceptAssessment.course,
            ConceptAssessment.section_code, ConceptAssessment.concept_code).where(
            ConceptAssessment.user_id == user_id, ConceptAssessment.course.in_(courses),
            ConceptAssessment.criterion_values.is_not(None)).distinct()).all()

    @staticmethod
    def of_concept(user_id: int, courses: list, concept_code: str) -> dict:
        """ Return the assessments with values of the user in the concept of the given code in the
        courses of the given names, by their section, as {(course, section code):
        ConceptRecord} """
        rows = db.session.scalars(db.select(ConceptAssessment).where(
            ConceptAssessment.user_id == user_id, ConceptAssessment.course.in_(courses),
            ConceptAssessment.concept_code == concept_code,
            ConceptAssessment.criterion_values.is_not(None)).order_by(ConceptAssessment.created,
            ConceptAssessment.id))
        records = {}
        for assessment in rows:
            records.setdefault((assessment.course, assessment.section_code),
                ConceptRecord()).assessments.append(assessment)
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

    @staticmethod
    def assessed_sections(sections) -> set:
        """ Return the given sections ((name of the course, code of the section)) that have
        assessments with values, which used their rubric of the concepts """
        if not sections:
            return set()
        section = db.tuple_(ConceptAssessment.course, ConceptAssessment.section_code)
        return { tuple(row) for row in db.session.execute(db.select(ConceptAssessment.course,
            ConceptAssessment.section_code).where(section.in_(sorted(sections)),
            ConceptAssessment.criterion_values.is_not(None)).distinct()) }

    def is_open(self, lock_minutes: int) -> bool:
        """ True if the professor may still change the assessment: they changed it less than the
        given minutes ago """
        return self.seconds_left(lock_minutes) > 0

    def seconds_left(self, lock_minutes: int) -> float:
        """ Return the seconds until the assessment closes, the given minutes after its last change:
        0 or less when it closed """
        closing = self.updated + datetime.timedelta(minutes=lock_minutes)
        return (closing - now()).total_seconds()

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

    def last_values(self) -> dict:
        """ Return the last value that the professor recorded in each criterion, and its
        assessment, as {position of the criterion: (value, assessment)}, without the criteria never
        recorded """
        values = {}
        for assessment in self.assessments:
            for position, value in enumerate(assessment.criterion_values or []):
                if value is not None:
                    values[position] = (value, assessment)
        return values

    def fractions(self, rubric) -> list:
        """ Return the fraction of the last value of each criterion of the rubric (Rubric), or None
        for the criteria never recorded. A new section with the code of a deleted one may have
        values of another rubric, so no fraction is more than 1 """
        values = self.last_values()
        return [min(criterion.scale.fraction(values[position][0]), 1)
            if position in values else None for position, criterion in enumerate(rubric.criteria)]

    def achievement(self, rubric) -> float | None:
        """ Return the achievement of the concept, a percentage: the fractions of the criteria of
        the rubric (Rubric) weighed by their weights, with 0 for a criterion never recorded, or
        None if no criterion has a value """
        fractions = self.fractions(rubric)
        if all(fraction is None for fraction in fractions):
            return None
        # The weights of the criteria are percentages
        return sum(criterion.weight * (fraction or 0)
            for criterion, fraction in zip(rubric.criteria, fractions))

    def recorded_achievement(self, rubric) -> float | None:
        """ Return the achievement of the concept in only the criteria with values, a percentage, or
        None if none of the ones that weigh has a value: the first criterion of an interview tells
        how the student does before the others are recorded, which achievement() counts as 0 """
        recorded = [(criterion.weight, fraction) for criterion, fraction
            in zip(rubric.criteria, self.fractions(rubric)) if fraction is not None]
        total = sum(weight for weight, _ in recorded)
        if not total:
            return None
        return 100 * sum(weight * fraction for weight, fraction in recorded) / total

def check_fields(body, rubric) -> dict:
    """ Return the fields of an assessment in the JSON body of a request (unchecked), an object
    with some of ASSESSMENT_FIELDS: the values of the criteria of the rubric (Rubric), a list with
    a value of its scale for each one, or None for a criterion without value, given as the
    criterion_values of ConceptAssessment, and the notes, texts of up to MAX_NOTES_LENGTH
    characters. Raise ValueError if it is not such an object, or it has none """
    if not isinstance(body, dict) or not body or not set(body) <= set(ASSESSMENT_FIELDS):
        raise ValueError('not fields of an assessment')
    fields = dict(body)
    if 'criteria' in fields:
        values = rubric.check_values(fields.pop('criteria'))
        fields['criterion_values'] = values if any(value is not None for value in values) \
            else None
    for field in set(fields) & set(NOTE_FIELDS):
        value = fields[field]
        # PostgreSQL does not keep the NUL character in texts
        if not isinstance(value, str) or len(value) > MAX_NOTES_LENGTH or '\0' in value:
            raise ValueError(f'invalid {field}')
    return fields

def concepts_grade(concept_map: ConceptMap, records: dict, rubric) -> dict | None:
    """ Return the grade of the concepts of a student with the given records ({concept code:
    ConceptRecord}), assessed with the rubric (Rubric): the achievement of every concept of the
    map, and the fraction of each criterion, weighed by the weight of the concepts, as percentages,
    with 0 for the concepts and criteria without values, as {'achievement': ..., 'criteria':
    [...]}; or None if the weights of the concepts of the map do not sum more than 0 """
    concepts = [concept for concept in concept_map.concepts.values() if concept.weight > 0]
    total = sum(concept.weight for concept in concepts)
    if total <= 0:
        return None
    achievement, criteria = 0.0, [0.0] * len(rubric.criteria)
    for concept in concepts:
        record = records.get(concept.code)
        if record is None:
            continue
        share = concept.weight / total
        achievement += share * (record.achievement(rubric) or 0)
        for position, fraction in enumerate(record.fractions(rubric)):
            criteria[position] += share * 100 * (fraction or 0)
    return { 'achievement': achievement, 'criteria': criteria }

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
