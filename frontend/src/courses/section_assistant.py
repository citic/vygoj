""" The assistants of the sections (#243): the users who help the professor of a section, whom the
professor names in the page of the section. It only tells who they are: it gives them no
permissions, neither in the section nor the role of assistant. Each row has a copy of the data of
the section, so the assistant keeps it in their résumé (resumes/) after the section or its course
is deleted. See "Assistants of a section" in design/readme.adoc """
import datetime

from courses.course_controller import CourseController
from courses.course_section import NO_YEAR, CourseSection
from courses.offered_section import MAX_SECTION_PROFESSORS
from db import db
from users import MAX_FULLNAME_LENGTH, User

# Most assistants of a section
MAX_ASSISTANTS = 20
# Longest title of a course and place of a section in their copies. Longer ones are cut
MAX_TITLE_LENGTH = 256
MAX_PLACE_LENGTH = 400
# Longest names of the professors of a section, with a comma and a space after each one
MAX_NAMES_LENGTH = MAX_SECTION_PROFESSORS * (MAX_FULLNAME_LENGTH + 2)

def now() -> datetime.datetime:
    """ Return the current time in UTC """
    return datetime.datetime.now(datetime.timezone.utc)

class SectionAssistant(db.Model):
    """ A user who is, or was, an assistant of a section """
    __tablename__ = 'section_assistants'
    # A user is an assistant of a section once
    __table_args__ = (db.UniqueConstraint('section_id', 'user_id'),)
    id = db.Column(db.Integer, primary_key=True)
    # Deleting the user deletes the row
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False,
        index=True)
    # None after the section is deleted: the user was its assistant anyway
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='SET NULL'))
    # Copy of the data of the section (section_copy()): the title of its course, its number, its
    # unit, institution, and campus, its year, None without it, its dates, if any, and the full
    # names of its professors, separated by commas
    course_title = db.Column(db.String(MAX_TITLE_LENGTH), nullable=False)
    number = db.Column(db.Integer, nullable=False)
    place = db.Column(db.String(MAX_PLACE_LENGTH), nullable=False)
    year = db.Column(db.Integer)
    start_date = db.Column(db.Date)
    end_date = db.Column(db.Date)
    professor_names = db.Column(db.String(MAX_NAMES_LENGTH), nullable=False)
    # Whether the résumé of the user shows it, as they choose
    shown = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    user = db.relationship(User)

    @staticmethod
    def of_section(section_id: int) -> list:
        """ Return the assistants of the section, by the full name of their users """
        return db.session.scalars(db.select(SectionAssistant).join(User)
            .where(SectionAssistant.section_id == section_id)
            .order_by(db.func.lower(User.fullname), User.username)).all()

    @staticmethod
    def of_user(user_id: int) -> list:
        """ Return the sections where the user is or was an assistant, in the order that their
        professors named them """
        return db.session.scalars(db.select(SectionAssistant).filter_by(user_id=user_id)
            .order_by(SectionAssistant.id)).all()

    @staticmethod
    def refresh(section: CourseSection):
        """ Copy the data of the section again to its assistants, after it changed, in the
        transaction of the request """
        assistants = SectionAssistant.of_section(section.id)
        values = section_copy(section) if assistants else {}
        for assistant in assistants:
            for name, value in values.items():
                setattr(assistant, name, value)

def section_copy(section: CourseSection) -> dict:
    """ Return the data of the section that its assistants keep, as columns of SectionAssistant """
    course = CourseController.load_course(section.course, section)
    title = (course.title if course else '') or section.course.name
    return {
        'course_title': title[:MAX_TITLE_LENGTH],
        'number': section.number,
        'place': section.place()[:MAX_PLACE_LENGTH],
        'year': None if section.year == NO_YEAR else section.year,
        'start_date': section.start_date,
        'end_date': section.end_date,
        'professor_names': ', '.join(professor.fullname for professor in section.professors
            if professor.fullname),
    }
