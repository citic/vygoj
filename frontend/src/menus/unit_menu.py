""" The academic units of the menu of the header (#250): the ones of the logged user, where they
work as a professor or that they head, and the other ones that they visit most lately
(menus/unit_visit.py) or gave a star to (menus/star.py). Visitors, and who has none of them, get
the first institutions. The pages of the units are public, so everybody may open all of them. See
"Menus of courses and units" in design/readme.adoc """
import typing

from flask_babel import gettext

from db import db
from menus.star import Star
from menus.unit_visit import UnitVisit
from units.academic_unit import AcademicUnit, institutions
from units.unit_professor import own_units
from users import has_role

# Most units of each list of the menu, at least as many as stars (MAX_STARS), which are all shown
MAX_UNITS = 10

class UnitItem(typing.NamedTuple):
    """ A unit, as the menu shows it """
    unit: AcademicUnit
    starred: bool = False
    # What the user is in the unit, e.g. Base unit
    notes: tuple = ()

    def details(self) -> str:
        """ Return the text below the short name of the unit: its name, or the unit that contains it
        if it has no acronym, and what the user is in it """
        parent = self.unit.parent
        name = self.unit.name if self.unit.acronym else parent and parent.short_name()
        return ' · '.join(filter(None, (name, *self.notes)))

class UnitMenu:
    """ The units of the menu of the logged user, or of a visitor, without id """

    def __init__(self, user_id: int | None):
        self.user_id = user_id
        self.stars = Star.unit_ids(user_id) if user_id else set()
        self.own = self.find_own() if user_id else []
        self.visited = self.find_visited() if user_id else []
        # Who has no units yet starts from the institutions
        self.institutions = [] if self.own or self.visited \
            else [UnitItem(unit) for unit in institutions()[:MAX_UNITS]]

    def find_own(self) -> list:
        """ Return the items of the units where the user works or that they head: the ones with a
        star first, and then their base units """
        notes = {}
        if has_role('professor'):
            for place in own_units(self.user_id):
                notes[place.unit] = (gettext('Base unit'),) if place.is_base else ()
        for unit in db.session.scalars(db.select(AcademicUnit)
                .where(AcademicUnit.head_id == self.user_id)
                .order_by(db.func.lower(AcademicUnit.name), AcademicUnit.id).limit(MAX_UNITS)):
            notes[unit] = (*notes.get(unit, ()), gettext('I head it'))
        # The sort keeps the order of the ones that are equal
        return sorted((UnitItem(unit, unit.id in self.stars, texts)
            for unit, texts in notes.items()), key=lambda item: not item.starred)

    def find_visited(self) -> list:
        """ Return the items of the other units with a star or that the user visits, the ones with a
        star first, and then the most visited ones """
        weight = db.func.coalesce(UnitVisit.current_weight(), 0)
        units = db.session.scalars(db.select(AcademicUnit)
            .outerjoin(UnitVisit, db.and_(UnitVisit.unit_id == AcademicUnit.id,
                UnitVisit.user_id == self.user_id))
            .where(db.or_(UnitVisit.unit_id.is_not(None), AcademicUnit.id.in_(self.stars)),
                AcademicUnit.id.not_in([item.unit.id for item in self.own]))
            .order_by(AcademicUnit.id.in_(self.stars).desc(), weight.desc(),
                db.func.lower(AcademicUnit.name), AcademicUnit.id).limit(MAX_UNITS))
        return [UnitItem(unit, unit.id in self.stars) for unit in units]
