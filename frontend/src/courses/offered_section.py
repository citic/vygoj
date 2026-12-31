""" The professors of a section (#176), and what an academic unit decides of it when it offers the
course in a term (#249): the offer that has it, the course of the institution, its professors,
schedule, room, and level of virtuality. See "Sections of an offer" and "Professors of a section" in
design/readme.adoc """
from flask_babel import gettext, lazy_gettext
from sqlalchemy.orm import declared_attr

from courses.section_audience import COMPLEMENTARY, FREE, SectionAudience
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
# not columns. The form of its professors never changes them
UNIT_FIELDS = ('offer_id', 'offered_course_id', 'kind', 'year', 'term', 'institution_id',
    'unit_ids', 'campus', 'campus_code', 'number', 'virtuality', 'room', 'currency')
# Most professors of a section
MAX_SECTION_PROFESSORS = 5

class SectionProfessor(db.Model):
    """ A professor of a section: who offered it with a course of their repos, or who the unit
    assigned to it. All of them teach it with the same permissions, whoever owns the repo that it
    shows """
    __tablename__ = 'section_professors'
    # Deleting the section or the user deletes the row
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        primary_key=True, index=True)
    # The place of the professor among the ones of the section, from 0
    position = db.Column(db.Integer, nullable=False)
    user = db.relationship(User)

def assigned_ids(user_id: int):
    """ Return the query of the ids of the sections whose professors have the user of the given id,
    also the ones of the offers in preparation, which they do not see yet """
    return db.select(SectionProfessor.section_id).where(SectionProfessor.user_id == user_id)

def in_term_of(model, item):
    """ Return the SQL condition of the rows of the model, the one of the sections or of the teams
    (offers/teaching_team.py), in the year and term of the given section, team, or offer, or of the
    ones of another model in a join. The free courses (#253), and the complementary ones (#260), are
    apart from the other ones, though their terms have the same name """
    return db.and_(model.year == item.year, model.term == item.term,
        model.kind == item.kind)

def team_period(item) -> str:
    """ Return where somebody coordinates the course of the section or team, for a text after "in":
    2027-I, or the open courses of 2027-I, which have another team """
    period = item.period()
    if item.kind == FREE:
        return gettext('the open courses of %(period)s', period=period) if period \
            else gettext('the permanent open courses')
    if item.kind == COMPLEMENTARY:
        return gettext('the complementary courses of %(period)s', period=period) if period \
            else gettext('the permanent complementary courses')
    return period

class OfferedInTerm(SectionAudience):
    """ The professors of a section (CourseSection), and the part of it that the unit which offers
    it decides. A section that a professor made by themselves is in no offer """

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

    @classmethod
    def shown_condition(cls):
        """ Return the SQL condition of the sections that exist for their professors and students:
        all but the ones of the offers in preparation, which only the unit sees """
        # Pylint takes the relationship for the method that declares it
        return ~cls.offer.has(published_at=None) # pylint: disable=no-member

    def is_shown(self) -> bool:
        """ Return whether the section exists for its professors and students, as
        shown_condition() """
        return self.offer is None or self.offer.is_published()

    def team_period(self) -> str:
        """ Return where the coordinator of the section, if any, coordinates its course """
        return team_period(self)

    @property
    def unit(self):
        """ The unit that offers the section, whose managers change it """
        return self.offer.unit

    @property
    def professor_ids(self) -> list:
        """ The ids of the professors of the section, in order """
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
    def professors(self) -> list:
        """ The users who teach the section, in order """
        return [link.user for link in self.professor_links]

    def professor_names(self) -> str:
        """ Return the names of the professors of the section, separated by commas """
        return ', '.join(user.fullname or user.username for user in self.professors)

    @property
    def enrolls_by_plan(self) -> bool:
        """ Whether the students enroll by themselves in the section because their study plan has
        its course (#260, students/admission.py), so it has no self-enrollment nor password that its
        professors choose: the unit offers it for its careers, or for the ones of other units """
        return self.offer_id is not None and not self.is_extracurricular

    @property
    def is_self_taught(self) -> bool:
        """ Whether the students of the section learn by themselves: it is of a complementary or
        free course (#253) and has no professors. The other sections without them wait for the unit
        to assign them """
        return self.is_extracurricular and not self.professor_links

    def no_professors(self) -> str:
        """ Return what the pages tell in the place of the professors of a section without them """
        return gettext('Without a professor') if self.is_self_taught else gettext('To be assigned')

    def first_modality(self) -> str:
        """ Return the modality of study (MODALITIES) that the section of an offer starts with,
        until somebody chooses another one in its settings """
        return 'self_paced' if self.is_self_taught else 'regular'

    def is_taught_by(self, user_id: int) -> bool:
        """ Return whether the user of the given id is a professor of the section """
        return user_id in self.professor_ids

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
