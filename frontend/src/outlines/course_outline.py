""" The outlines of the courses of the study plans, their official programs (programas del curso),
in the database. A course has a version for each term from which an outline rules it, published by
who heads the unit that teaches it, and at most one that is not published yet, which they loaded
from the file of a curriculum (outlines/curriculum_load.py) and only they see. The outline in force
in a term is the last one published that starts in it or before, so the sections of previous terms
keep theirs. See "Course outlines" in design/readme.adoc """
import datetime
import json

from courses.section_calendar import today
from db import db, is_id
from degrees.degree import TERM_MONTHS
from units.academic_unit import AcademicUnit

class CourseOutline(db.Model):
    """ An outline of a course of an institution """
    __tablename__ = 'course_outlines'
    __table_args__ = (
        # Two outlines never start in the same term
        db.UniqueConstraint('course_id', 'start_year', 'start_term'),
        db.CheckConstraint("start_year IS NOT NULL OR start_term = ''",
            name='course_outlines_start_term_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # The course (degrees/plan_course.py), which is not deleted while it has a published outline
    course_id = db.Column(db.Integer, db.ForeignKey('institution_courses.id', ondelete='CASCADE'),
        nullable=False)
    # Its fields (outlines/outline_content.py). The type is not JSONB, which does not keep the order
    # of the keys, the one of the objectives, topics, and concepts
    content = db.Column(db.JSON, nullable=False)
    # Year and term (one of TERMS of courses/course_section.py, or empty) from which it is in force,
    # or None and empty while it is not published
    start_year = db.Column(db.Integer)
    start_term = db.Column(db.String(3), nullable=False, default='')
    # When its content was loaded
    loaded_at = db.Column(db.DateTime(timezone=True), nullable=False,
        default=lambda: datetime.datetime.now(datetime.timezone.utc))
    course = db.relationship('InstitutionCourse')

    @staticmethod
    def find(outline_id: int) -> 'CourseOutline | None':
        """ Return the outline of the given id, or None """
        return db.session.get(CourseOutline, outline_id) if is_id(outline_id) else None

    @staticmethod
    def of_courses(course_ids: list, with_content: bool = True) -> dict:
        """ Return the outlines of the courses, by the ids of the courses, {id: CourseOutline[]}:
        first the one that is not published, and then from the last one that starts. Without their
        content, which may be large, it is read when somebody asks for it """
        outlines = { course_id: [] for course_id in course_ids }
        options = () if with_content else (db.defer(CourseOutline.content),)
        for outline in db.session.scalars(db.select(CourseOutline).options(*options)
                .where(CourseOutline.course_id.in_(outlines))):
            outlines[outline.course_id].append(outline)
        for versions in outlines.values():
            versions.sort(key=lambda outline: outline.start_date() or datetime.date.max,
                reverse=True)
        return outlines

    @staticmethod
    def in_force(course_ids: list, date: datetime.date) -> dict:
        """ Return the outline of each course that is in force on the date, {course id:
        CourseOutline}, the last published one that starts on it or before. The courses without one
        are left out """
        found = {}
        for course_id, versions in CourseOutline.of_courses(course_ids).items():
            outline = next((outline for outline in versions if outline.is_published
                and outline.start_date() <= date), None)
            if outline:
                found[course_id] = outline
        return found

    @staticmethod
    def shown(course_ids: list, date: datetime.date) -> dict:
        """ Return the outline of each course that the curricula show on the date, as in_force(),
        or else the first one that will be """
        found = {}
        for course_id, versions in CourseOutline.of_courses(course_ids, False).items():
            published = [outline for outline in versions if outline.is_published]
            outline = next((outline for outline in published if outline.start_date() <= date),
                published[-1] if published else None)
            if outline:
                found[course_id] = outline
        return found

    @property
    def unit(self) -> AcademicUnit:
        """ The unit that teaches the course, whose managers publish its outlines """
        return self.course.unit

    @property
    def is_published(self) -> bool:
        """ Whether everybody sees it """
        return self.start_year is not None

    def start_date(self) -> datetime.date | None:
        """ Return the day when it starts, estimated from its term, as the one of a study plan
        (TERM_MONTHS of degrees/degree.py), or None if it is not published """
        return term_day(self.start_year, self.start_term) if self.is_published else None

    def start_name(self) -> str:
        """ Return the year and term when it starts, e.g. 2027-I, or an empty text if it is not
        published """
        return '-'.join(str(part) for part in (self.start_year, self.start_term) if part)

    def has_content(self, content: dict) -> bool:
        """ Return whether the outline has the same content, in the same order """
        return json.dumps(self.content) == json.dumps(content)

def term_day(year: int, term: str) -> datetime.date:
    """ Return the day when the term of the year starts, estimated (TERM_MONTHS), which tells the
    outline in force of a section or an offer, or today for the ones of no year, which never end """
    return datetime.date(year, TERM_MONTHS[term], 1) if year else today()

# A course has one outline that is not published at most
db.Index('course_outlines_draft_key', CourseOutline.course_id, unique=True,
    postgresql_where=CourseOutline.start_year.is_(None))
