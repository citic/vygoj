""" What the professors write in the letter to the students of a section (carta al estudiante): its
methodology, and its bibliographic references, if they are not the ones of the outline of the
course. Everything else in the letter (syllabi/syllabus_page.py) is in other places already. Each
section has its own row, but once somebody coordinates its course, only they write it, in all the
sections of the team at once, as its settings. See "Letters to the students" in
design/readme.adoc """
import datetime

from db import db

def now() -> datetime.datetime:
    """ Return the current time in UTC """
    return datetime.datetime.now(datetime.timezone.utc)

class SectionSyllabus(db.Model):
    """ The texts of the letter of a section, which has none until somebody saves them """
    __tablename__ = 'section_syllabi'
    # Deleting the section deletes the row
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        primary_key=True)
    # Paragraphs in Markdown (content/rich_text.py), or empty
    methodology = db.Column(db.Text, nullable=False, default='')
    # The texts of the references, in their order, or None for the ones of the outline that rules
    # the section, which may be published later
    own_references = db.Column(db.JSON(none_as_null=True))
    # Who saved it, whose next sections of the course start with it, or None after their account is
    # deleted, and when
    author_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), index=True)
    saved_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    section = db.relationship('CourseSection', back_populates='syllabus')

    def texts(self) -> tuple:
        """ Return what the professors wrote, to compare it """
        return self.methodology, self.own_references

def write_syllabus(sections: list, texts: tuple, user_id: int | None) -> list:
    """ Give the sections (CourseSection) the texts of their letters (SectionSyllabus.texts()),
    written by the user, in the transaction of the request, and return the sections whose letter
    changed. The user is also the author of a letter that they save without changes """
    changed = []
    for section in sections:
        syllabus = section.syllabus
        if syllabus is None or syllabus.texts() != texts:
            changed.append(section)
        if syllabus is None:
            section.syllabus = syllabus = SectionSyllabus()
        syllabus.methodology, syllabus.own_references = texts
        syllabus.author_id, syllabus.saved_at = user_id, now()
    return changed

def team_syllabus(sections: list) -> SectionSyllabus | None:
    """ Return the letter that another section of the team of the given ones takes, or None if
    nobody wrote any """
    return next((section.syllabus for section in sections if section.syllabus), None)

def take_syllabus(section, sections: list):
    """ Give the section the letter of the other ones of its team, if they have it """
    syllabus = team_syllabus(sections)
    if syllabus is not None:
        write_syllabus([section], syllabus.texts(), syllabus.author_id)
