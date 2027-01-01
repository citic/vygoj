""" The teaching teams (cátedras, #176): the professors who teach the sections of a course of an
institution in a term, whatever unit or campus offers each one, and who coordinates them. The
sections tell who the professors are, so a team only keeps its coordinator, who changes the settings
and the assessment of all of them (courses/section_team.py), and it owns the assessment schemes,
rubrics, and scales that they apply (courses/scheme_owner.py). If the institution lets them, they
may also see the grades of its sections (#255). See "Teaching teams" in design/readme.adoc """
from sqlalchemy.orm import joinedload

from courses.course_section import NO_TERM_LETTER, TERM_LETTERS
from courses.offered_section import in_term_of
from courses.section_audience import REGULAR
from courses.section_period import period_name
from db import db
from degrees.plan_course import InstitutionCourse, bare_code
from users import User

class TeachingTeam(db.Model):
    """ The team of a course in a term. It is stored once somebody names its coordinator """
    __tablename__ = 'teaching_teams'
    __table_args__ = (
        db.UniqueConstraint('course_id', 'year', 'term', 'kind',
            name='teaching_teams_term_key'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # A course is only deleted while no plan nor section has it, so its teams go with it
    course_id = db.Column(db.Integer, db.ForeignKey('institution_courses.id', ondelete='CASCADE'),
        nullable=False)
    # The ones of its sections: a year and a term, one of TERMS, which the complementary and
    # free courses may not have (NO_YEAR and empty)
    year = db.Column(db.Integer, nullable=False)
    term = db.Column(db.String(3), nullable=False)
    # The kind of its sections (SectionAudience.kind). The ones of the complementary and free
    # courses are not mixed with the other ones of the course in the term
    kind = db.Column(db.String(16), nullable=False, default=REGULAR, server_default=REGULAR)
    # Who coordinates the team, who may teach none of its sections, or None if nobody does. The
    # team stays without coordinator if their account is deleted
    coordinator_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'),
        index=True)
    # Whether the coordinator sees the grades of the sections that others teach, which who names
    # them decides, and only while the institution allows it (gives_grades())
    sees_grades = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    course = db.relationship(InstitutionCourse)
    coordinator = db.relationship(User)

    def period(self) -> str:
        """ Return the year and term of the team, as CourseSection.period(), e.g. 2027-I """
        return period_name(self.year, self.term)

    def may_give_grades(self) -> bool:
        """ Return whether the institution lets its units give coordinators the permission to see
        grades """
        return self.course.unit.institution().coordinators_see_grades

    def gives_grades(self) -> bool:
        """ Return whether the coordinator has that permission now """
        return self.coordinator_id is not None and self.sees_grades and self.may_give_grades()

    def code(self) -> str:
        """ Return the code of the team, its institution, course, and term, as the codes of its
        sections have it, e.g. UCR-CI0113-2027a, or UCR-CI0113-0000x-free for the permanent offer of
        free courses """
        suffix = '' if self.kind == REGULAR else f'-{self.kind}'
        return (f'{self.course.unit.institution().short_name()}-'
            f'{bare_code(self.course.code).upper()}-{self.year:04d}'
            f'{TERM_LETTERS.get(self.term, NO_TERM_LETTER)}{suffix}')

def find_teams(course_ids, item) -> list:
    """ Return the teams of the courses of the given ids in the term of the given section, team, or
    offer, with their coordinators """
    return db.session.scalars(db.select(TeachingTeam)
        .options(joinedload(TeachingTeam.coordinator))
        .where(TeachingTeam.course_id.in_(course_ids), in_term_of(TeachingTeam, item))
        .order_by(TeachingTeam.id)).all()
