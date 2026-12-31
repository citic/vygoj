""" Whom a section is for (#260): the students of the study plans that have its course, or only the
ones of the careers that it is reserved for, the students of the institution, or everybody. Who
enrolls in it by themselves follows from this (students/admission.py). See "Enrollment by study
plan" in design/readme.adoc """
from sqlalchemy.orm import declared_attr

from db import db

# Kinds of sections (kind), by the courses of the offer that has them: the ones of the careers and
# the service ones, which the students of the study plans take, the complementary ones, which any
# student of the institution may take, and the free ones, which everybody may take. A section that a
# professor offers by themself is regular
REGULAR, COMPLEMENTARY, FREE = 'regular', 'complementary', 'free'
# The lists of the home page (courses/home_page.py) with the open sections of each kind
OPEN_LISTS = { REGULAR: 'available_courses', COMPLEMENTARY: 'complementary_courses',
    FREE: 'free_courses' }
# Most careers that a section is reserved for
MAX_RESERVED_DEGREES = 10

# The careers that each section is reserved for, whose units pay for it. A section without them is
# for all the ones that have its course. Deleting a degree, which has no students, deletes its
# reservations
section_degrees = db.Table('section_degrees',
    db.Column('section_id', db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        primary_key=True),
    db.Column('degree_id', db.Integer, db.ForeignKey('degrees.id', ondelete='CASCADE'),
        primary_key=True, index=True))

class SectionAudience:
    """ The part of a section (CourseSection) about whom it is for """

    # REGULAR, COMPLEMENTARY, or FREE, the one of its offer (PlanOffer.kind), which never changes.
    # The section has a copy, because the queries of the sections of a team ask it (in_term_of() of
    # courses/offered_section.py)
    kind = db.Column(db.String(16), nullable=False, default=REGULAR, server_default=REGULAR)

    @declared_attr
    def reserved_degrees(self):
        """ The careers (Degree) that the section is reserved for, by their codes, or none. Only the
        sections that enrolls_by_plan have them """
        return db.relationship('Degree', secondary=section_degrees, order_by='Degree.code')

    @property
    def is_extracurricular(self) -> bool:
        """ Whether the section is of a complementary or free course, which is of no career """
        # A section that is not stored yet has no kind
        return self.kind in (COMPLEMENTARY, FREE)

    def home_list(self, is_enrolled: bool) -> str:
        """ Return the id of the list of the home page that has the section, for a user who is
        enrolled in it, or who may enroll. The complementary and free courses have one for both """
        return 'enrolled_courses' if is_enrolled and not self.is_extracurricular \
            else OPEN_LISTS[self.kind]

    def reserved_names(self) -> str:
        """ Return the names of the careers that the section is reserved for, separated by commas,
        or an empty text. The ones of several levels have the same name """
        # Pylint takes the relationship for the method that declares it
        return ', '.join(dict.fromkeys(degree.title
            for degree in self.reserved_degrees)) # pylint: disable=not-an-iterable
