""" The academic units that offer a section together, inside its institution. See "Sections" of
"Academic units" in design/readme.adoc """
from sqlalchemy.orm import declared_attr

from db import db
from units.academic_unit import AcademicUnit

# Most academic units that offer a section together
MAX_SECTION_UNITS = 10

class SectionUnit(db.Model):
    """ An academic unit that offers a section, inside the institution of the section """
    __tablename__ = 'section_units'
    # Deleting the section deletes its units. A unit with sections is not deleted
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        primary_key=True)
    unit_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), primary_key=True,
        index=True)
    # The place of the unit among the ones of the section, from 0, the main one, whose logo
    # represents the section
    position = db.Column(db.Integer, nullable=False)
    unit = db.relationship(AcademicUnit)

class OfferedByUnits:
    """ The part of a section (CourseSection) about who offers it: its institution, and the units
    of it that offer the section, if any """

    # The institution of the section, an academic unit without parent, whose calendar tells the
    # weeks without lessons, or None for an independent section. An institution with sections is
    # not deleted
    institution_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), index=True)

    @declared_attr
    def institution(self):
        """ The AcademicUnit of institution_id """
        return db.relationship(AcademicUnit)

    @declared_attr
    def unit_links(self):
        """ The rows of SectionUnit of the units that offer the section, if any, in order, loaded
        with the section """
        return db.relationship(SectionUnit, order_by=SectionUnit.position, lazy='selectin',
            cascade='all, delete-orphan', passive_deletes=True)

    @property
    def unit_ids(self) -> list:
        """ The ids of the academic units that offer the section, the main one first """
        return [link.unit_id for link in self.unit_links]

    @unit_ids.setter
    def unit_ids(self, unit_ids: list):
        """ Change the units of the section, keeping the rows of the ones that it had """
        links = { link.unit_id: link for link in self.unit_links }
        self.unit_links = [links.get(unit_id) or SectionUnit(unit_id=unit_id)
            for unit_id in unit_ids]
        for position, link in enumerate(self.unit_links):
            link.position = position

    def offering_units(self) -> list:
        """ Return the units that offer the section, the main one first, followed by its
        institution, as the pages show them, or none for an independent section """
        return [link.unit for link in self.unit_links] + ([self.institution]
            if self.institution else [])
