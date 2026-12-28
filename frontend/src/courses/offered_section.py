""" What an academic unit decides of a section when it offers the course in a term (#249), before a
professor opens it with one of their courses: the offer that has it, the course of the institution,
its professors, schedule, room, and level of virtuality. See "Sections of an offer" in
design/readme.adoc """
from flask_babel import lazy_gettext
from sqlalchemy.orm import declared_attr

from courses.section_schedule import SectionLesson, write_lessons, write_schedule
from db import db
from users import User

# Levels of virtuality of the lessons, from the most virtual, as {value: name}. They only inform:
# VygOJ does the same with all of them. It is not the modality of study (MODALITIES)
VIRTUALITIES = {
    'virtual': lazy_gettext('Virtual'),
    'high': lazy_gettext('Highly virtual'),
    'blended': lazy_gettext('Blended'),
    'low': lazy_gettext('Slightly virtual'),
    'in_person': lazy_gettext('In person'),
}
MAX_ROOM_LENGTH = 100
# Fields of a section of an offer that the unit decides, with its professors and lessons, which are
# not columns. The form of the professor who opens it never changes the ones that it has
UNIT_FIELDS = ('offer_id', 'offered_course_id', 'year', 'term', 'institution_id', 'unit_ids',
    'campus', 'campus_code', 'number', 'virtuality', 'room', 'currency')
# Most professors of a section
MAX_SECTION_PROFESSORS = 5

class SectionProfessor(db.Model):
    """ A user who will teach a section that a unit offers. It gives them no permissions: the
    professor of a section is who opens it with a course of their repos """
    __tablename__ = 'section_professors'
    # Deleting the section or the user deletes the row
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        primary_key=True, index=True)
    # The place of the professor among the ones of the section, from 0
    position = db.Column(db.Integer, nullable=False)
    user = db.relationship(User)

class OfferedInTerm:
    """ The part of a section (CourseSection) that the unit which offers it decides. A section that
    a professor made by themselves is in no offer """

    # The offer that made the section, whose unit changes it, and the course of the institution,
    # both or none. The sections of an offer, and the courses that have sections, are not deleted
    # before them
    offer_id = db.Column(db.Integer, db.ForeignKey('plan_offers.id'), index=True)
    offered_course_id = db.Column(db.Integer, db.ForeignKey('institution_courses.id'))
    # A key of VIRTUALITIES, or empty if nobody told it
    virtuality = db.Column(db.String(16), nullable=False, default='', server_default='')
    # The place of the lessons as a text, or empty
    room = db.Column(db.String(MAX_ROOM_LENGTH), nullable=False, default='', server_default='')

    @declared_attr
    def offer(self):
        """ The PlanOffer of offer_id """
        return db.relationship('PlanOffer')

    @declared_attr
    def offered_course(self):
        """ The InstitutionCourse of offered_course_id """
        return db.relationship('InstitutionCourse')

    @declared_attr
    def lessons(self):
        """ The rows of SectionLesson of the section, in the order of the week """
        return db.relationship(SectionLesson, cascade='all, delete-orphan', passive_deletes=True,
            order_by=(SectionLesson.day, SectionLesson.start_time))

    @declared_attr
    def professor_links(self):
        """ The rows of SectionProfessor of the section, in order """
        return db.relationship(SectionProfessor, order_by=SectionProfessor.position,
            cascade='all, delete-orphan', passive_deletes=True)

    @property
    def unit(self):
        """ The unit that offers the section, whose managers change it """
        return self.offer.unit

    @property
    def professor_ids(self) -> list:
        """ The ids of the users who will teach the section, in order """
        return [link.user_id for link in self.professor_links]

    @professor_ids.setter
    def professor_ids(self, user_ids: list):
        """ Change the professors of the section, keeping the rows of the ones that it had """
        links = { link.user_id: link for link in self.professor_links }
        self.professor_links = [links.get(user_id) or SectionProfessor(user_id=user_id)
            for user_id in user_ids]
        for position, link in enumerate(self.professor_links):
            link.position = position

    @property
    def lesson_times(self) -> list:
        """ The lessons of the section, as [(day, start, end)] """
        return [lesson.times() for lesson in self.lessons]

    @lesson_times.setter
    def lesson_times(self, times: list):
        """ Change the lessons of the section, keeping the rows of the ones that it had """
        lessons = { lesson.times(): lesson for lesson in self.lessons }
        self.lessons = [lessons.get((day, start, end)) or SectionLesson(day=day, start_time=start,
            end_time=end) for day, start, end in times]

    @property
    def has_schedule(self) -> bool:
        """ Whether the unit told when, where, or how the lessons are, for the pages """
        return bool(self.lessons or self.room or self.virtuality)

    def lesson_texts(self) -> list:
        """ Return the text of each lesson of the section in the language of the user """
        return write_lessons(self.lesson_times)

    def schedule(self) -> str:
        """ Return the schedule of the section in the language of the user """
        return write_schedule(self.lesson_times)

    def leave_offer(self):
        """ Take the section, which a professor opened, out of its offer. It stays with them and its
        students, with the schedule and room that these ones know """
        self.offer = self.offered_course = None
        self.professor_ids = []

    def replace_in_offer(self) -> 'OfferedInTerm':
        """ Take the section, which a professor opened, out of its offer, and return the one that
        takes its place there, with what the unit decided, for its professors to open """
        section = type(self)(**{ name: getattr(self, name) for name in UNIT_FIELDS },
            modality='regular', **self.offer.section_dates())
        section.professor_ids = self.professor_ids
        section.lesson_times = self.lesson_times
        self.leave_offer()
        # Two sections of an offer never share their number, not even for a moment
        db.session.flush()
        db.session.add(section)
        return section
