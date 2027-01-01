""" What the logged user may do with the academic units. An administrator manages all of them. Who
heads a unit manages the ones inside it, at any level: adds, changes, moves, and deletes them, and
chooses their heads, but never changes their own unit nor who heads it, which is up to the ones who
manage it. Nobody but the administrators manages an institution, so who heads one, its rector, does
change its settings, except what tells it from the others, and who heads it (#257). It depends on
the units that the user heads now, never on their roles. See "Units managed by their heads" in
design/readme.adoc """
import flask

from db import db
from units.academic_unit import AcademicUnit, lock_units
from users import User, is_admin

class UnitAccess:
    """ The units that the logged user manages, read from the database in each request """

    def __init__(self, is_public: bool = False):
        """ Find the units that the user heads. Stop the request with 403 if the user is not an
        administrator nor heads any, unless it is for a public page, where they manage nothing """
        self.is_admin = is_admin()
        self.headed = set()
        self.find_headed()
        if not is_public:
            self.require_any()

    @staticmethod
    def for_change() -> 'UnitAccess':
        """ Return the access of a request that changes the units, locked (lock_units()) since the
        units that the user heads were read, so nobody changes a unit after losing it. Other users
        are stopped before the lock, which they would keep busy """
        access = UnitAccess()
        lock_units()
        access.find_headed()
        access.require_any()
        return access

    def find_headed(self):
        """ Read the ids of the units that the user heads, which an administrator does not need """
        if self.is_admin:
            return
        user_id = User.logged_id()
        # A visitor has no id, and comparing head_id with None would find the units without head
        self.headed = set() if user_id is None else set(db.session.scalars(
            db.select(AcademicUnit.id).where(AcademicUnit.head_id == user_id)))

    def require_any(self):
        """ Stop the request with 403 if the user manages no unit """
        self.require(self.is_admin or bool(self.headed))

    def heads(self, unit: AcademicUnit) -> bool:
        """ Return whether the user heads the unit """
        return unit.id in self.headed

    def institutions(self) -> list:
        """ Return the institutions of the units that the user heads """
        return list({ unit.institution() for unit in map(AcademicUnit.find, self.headed) if unit })

    def may_add(self, unit: AcademicUnit) -> bool:
        """ Return whether the user may put units inside the given one: they manage or head it """
        return self.is_admin or any(map(self.heads, unit.path()))

    def manages(self, unit: AcademicUnit) -> bool:
        """ Return whether the user may change and delete the unit, and choose its head: they head
        a unit that contains it, not only itself """
        return self.is_admin or any(map(self.heads, unit.path()[:-1]))

    def configures(self, unit: AcademicUnit) -> bool:
        """ Return whether the user may change the settings of the unit: they manage it, or head
        that institution, whose identity they do not change (UnitForm.fix_identity()). They also
        change the calendar of an institution, and import its units """
        return self.manages(unit) or unit.parent_id is None and self.heads(unit)

    @staticmethod
    def sees_grades(unit: AcademicUnit) -> bool:
        """ Return whether the user sees the grades of the students of the degrees of the unit: only
        who heads the unit itself (#255). They are confidential, so neither the administrators nor
        the heads of the units that contain it see them, though they manage its students """
        return unit.head_id is not None and unit.head_id == User.logged_id()

    def sees(self, rows: list) -> bool:
        """ Return whether the user may see the institution of the rows (unit_tree()): they manage
        it or a unit of it """
        return self.is_admin or any(self.heads(row.unit) for row in rows)

    @staticmethod
    def require(allowed: bool):
        """ Stop the request with 403 if the user may not do what it asks for """
        if not allowed:
            flask.abort(403)
