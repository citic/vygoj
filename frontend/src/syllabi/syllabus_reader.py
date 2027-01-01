""" Who may open the letters to the students of the sections. They are not public, as the outlines
are: they have the emails of people. See "Letters to the students" in design/readme.adoc """
import functools

from courses.course_section import CourseSection, Enrollment
from courses.section_team import coordinator_ids
from db import db
from students.admission import Admission
from units.unit_access import UnitAccess
from users import User, has_role

class SyllabusReader:
    """ The logged user, or a visitor, who opens no letter """

    def __init__(self):
        self.user_id = User.logged_id()
        self.access = UnitAccess(is_public=True)

    @functools.cached_property
    def admission(self) -> Admission:
        """ The sections where they may enroll """
        return Admission(self.user_id)

    def belongs(self, sections: list) -> set:
        """ Return the ids of the given sections that the user has something to do with: they are a
        student of it, teach it, coordinate its course, or manage the unit that offers it. They also
        see the emails of its assistants """
        if self.user_id is None:
            return set()
        ids = [section.id for section in sections]
        found = set(db.session.scalars(db.select(Enrollment.section_id).where(
            Enrollment.user_id == self.user_id, Enrollment.section_id.in_(ids),
            Enrollment.is_active())))
        if has_role('professor'):
            found |= { section.id for section in sections if section.is_taught_by(self.user_id) }
            found |= { section_id for section_id, user_id in coordinator_ids(ids).items()
                if user_id == self.user_id }
        return found | { section.id for section in sections if self.access.may_add(section.unit) }

    def readable(self, sections: list) -> set:
        """ Return the ids of the given sections whose letters the user may open: the ones that they
        belong to, and the open ones where they may enroll, so they know what they would take. The
        letters of an offer in preparation do not exist yet """
        if self.user_id is None:
            return set()
        shown = [section for section in sections if section.is_shown()]
        found = self.belongs(shown)
        return found | { section.id for section in shown
            if section.id not in found and self.may_enroll(section) }

    def may_enroll(self, section: CourseSection) -> bool:
        """ Return whether the user may enroll in the section by themselves, now or when it
        starts """
        return section.is_open() and self.admission.obstacle(section) is None
