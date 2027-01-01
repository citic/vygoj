""" Academic units: the organization of the institutions whose professors offer courses. A unit,
e.g. a faculty, a school, or a department, is inside another one, its parent, and a unit without
parent is an institution, e.g. a university. So the units of an institution are a tree, of at most
MAX_LEVELS levels and MAX_UNITS units. Each unit may have a head, the user who directs or
coordinates it, whatever the institution calls that position. The heads of the units have the
staff role, which nobody else has (update_staff()). A unit may have a website and a logo
(units/unit_logo.py). Sections of courses are offered by a unit, which tells their institution. See
"Academic units" in design/readme.adoc """

import collections
import secrets
import typing

import sqlalchemy
from flask_babel import lazy_gettext

from activity_log import log_event
from db import db, is_id
from users import User, sorted_roles

# Types of an institution, by who controls it, as {value: name}. A public one belongs to the state,
# to teach, and a governmental one is another entity of it that also teaches, e.g. a ministry
INSTITUTION_TYPES = {
    'public': lazy_gettext('Public'),
    'governmental': lazy_gettext('Governmental'),
    'private': lazy_gettext('Private'),
    'nonprofit': lazy_gettext('Private non-profit'),
    'international': lazy_gettext('International'),
}
# Longest name and acronym of a unit, the sizes of their columns
MAX_NAME_LENGTH = 128
MAX_ACRONYM_LENGTH = 16
# Longest code of a unit, the size of its column. The ones of the degrees that every unit
# has, and of their plans, start with it (degrees/unit_degree.py), so it leaves room for them
MAX_UNIT_CODE_LENGTH = 12
# Longest addresses of its website and of its logo in another server, the sizes of their columns
MAX_WEBSITE_LENGTH = 200
MAX_LOGO_URL_LENGTH = 255
# Fewest and most letters of a prefix of the codes of its courses, and most prefixes of a unit
MIN_PREFIX_LENGTH, MAX_PREFIX_LENGTH = 2, 4
MAX_PREFIXES = 10
# Longest name of a campus, and range of its codes, e.g. 11 for Sede Rodrigo Facio, 0 without code
MAX_CAMPUS_LENGTH = 64
MIN_CAMPUS_CODE, MAX_CAMPUS_CODE = 0, 99
# Longest domain of the emails of an institution, the size of its column
MAX_DOMAIN_LENGTH = 120
# Most levels of the units of an institution, counting the institution, which bound the walks from
# a unit to its institution, and most units of an institution
MAX_LEVELS = 8
MAX_UNITS = 1000
# Role of the users who head a unit (users.ROLES)
HEAD_ROLE = 'staff'
# Spaces before the name of a unit for each level, in the lists of options
LEVEL_INDENT = '\N{NO-BREAK SPACE}' * 4

class AcademicUnit(db.Model):
    """ An institution, or a unit inside another one """
    __tablename__ = 'academic_units'
    __table_args__ = (
        db.CheckConstraint("name <> ''", name='academic_units_name_check'),
        db.CheckConstraint("code <> ''", name='academic_units_code_check'),
        db.CheckConstraint('parent_id <> id', name='academic_units_parent_id_check'),
        db.CheckConstraint('parent_id IS NULL OR NOT skips_holy_week',
            name='academic_units_skips_holy_week_check'),
        db.CheckConstraint('logo_url IS NULL OR logo_guid IS NULL',
            name='academic_units_logo_check'),
        db.CheckConstraint('parent_id IS NULL OR institution_type IS NULL',
            name='academic_units_institution_type_check'),
        db.CheckConstraint('parent_id IS NULL OR NOT coordinators_see_grades',
            name='academic_units_coordinators_see_grades_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # The unit that contains this one, or None for an institution. A unit is deleted with the ones
    # inside it
    parent_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), index=True)
    # Its name, unique in its parent (or among the institutions) without regard to case
    name = db.Column(db.String(MAX_NAME_LENGTH), nullable=False)
    # The type of an institution, a key of INSTITUTION_TYPES, or None while nobody chose it. Always
    # None in a unit inside another one
    institution_type = db.Column(db.String(16))
    # Its short name, e.g. ECCI, or None
    acronym = db.Column(db.String(MAX_ACRONYM_LENGTH))
    # Its code in its institution, e.g. 4207, or None. Only of one unit of it (code_units())
    code = db.Column(db.String(MAX_UNIT_CODE_LENGTH))
    # The letters that start the codes of the courses that it teaches, e.g. MA of MA-0291, in upper
    # case. A prefix is only of one unit of the institution (prefix_units())
    course_prefixes = db.Column(db.ARRAY(db.String(MAX_PREFIX_LENGTH)), nullable=False,
        default=list)
    # The campus (recinto) where it is and its code in the institution, part of the code of the
    # sections, which take both from the unit that offers them (own_campus()). An empty name and 0
    # for a unit in the campus of the one that contains it
    campus = db.Column(db.String(MAX_CAMPUS_LENGTH), nullable=False, default='', server_default='')
    campus_code = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    # The user who directs or coordinates it, if any. The unit stays without head when its user is
    # deleted
    head_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), index=True)
    # The address of its website (https), or None
    website = db.Column(db.String(MAX_WEBSITE_LENGTH))
    # Its logo (units/unit_logo.py): the address of an image in a server of MEDIA_HOSTS, or the guid
    # of the one that somebody sent, which names its file and its URL. None of both without logo
    logo_url = db.Column(db.String(MAX_LOGO_URL_LENGTH))
    logo_guid = db.Column(db.String(32), unique=True)
    # Whether an institution has no lessons in Holy Week, part of the calendar that its units share
    # (units/institution_calendar.py). Always false in a unit inside another one
    skips_holy_week = db.Column(db.Boolean, nullable=False, default=False)
    # Whether an institution lets its units give who coordinates a course the permission to see the
    # grades of the sections that others teach (TeachingTeam.sees_grades). Always false in a unit
    # inside another one
    coordinators_see_grades = db.Column(db.Boolean, nullable=False, default=False,
        server_default=db.false())
    # A new guid for each change of the study plans of an institution or of the outlines of their
    # courses, so the workers leave the versions of the courses that they keep with the previous
    # concepts and requisites (outlines/course_place.py). None before the first one, and in a unit
    # inside another one
    curriculum_guid = db.Column(db.String(32))
    parent = db.relationship('AcademicUnit', remote_side=[id])
    head = db.relationship(User)
    # The domains of the emails that an institution gives to its people (InstitutionDomain), in
    # alphabetical order. Always empty in a unit inside another one
    domains = db.relationship('InstitutionDomain', order_by='InstitutionDomain.domain',
        cascade='all, delete-orphan', passive_deletes=True, back_populates='institution')

    def renew_curriculum(self):
        """ Give the institution of the unit another curriculum_guid, in the transaction of the
        request that changes a study plan or an outline """
        self.institution().curriculum_guid = secrets.token_hex(16)

    @staticmethod
    def find(unit_id: int) -> 'AcademicUnit | None':
        """ Return the unit of the given id, or None """
        return db.session.get(AcademicUnit, unit_id) if is_id(unit_id) else None

    def path(self) -> list:
        """ Return the units from the institution to this one, both included """
        units = [self]
        # Changes check the levels of the tree. The bound stops the walk whatever the rows have
        while units[0].parent is not None and len(units) < MAX_LEVELS:
            units.insert(0, units[0].parent)
        return units

    def institution(self) -> 'AcademicUnit':
        """ Return the institution of the unit, the unit itself if it has no parent """
        return self.path()[0]

    def short_name(self) -> str:
        """ Return the acronym of the unit, or its name without one """
        return self.acronym or self.name

    def full_name(self) -> str:
        """ Return the name of the unit with its acronym, if any, e.g. 'School of Physics (EF)' """
        return f'{self.name} ({self.acronym})' if self.acronym else self.name

    def email_domains(self) -> list:
        """ Return the names of the domains of the institution, e.g. ['ucr.ac.cr'], or an empty list
        for a unit inside another one """
        return [domain.domain for domain in self.domains] if self.parent_id is None else []

    def set_email_domains(self, names: list):
        """ Give the institution the domains of the given names and no others, in the transaction of
        the request """
        current = { domain.domain: domain for domain in self.domains }
        self.domains = [current.get(name) or InstitutionDomain(domain=name) for name in names]

    def type_name(self) -> str:
        """ Return the name of the type of the institution, or an empty text without one """
        return str(INSTITUTION_TYPES.get(self.institution_type, ''))

    def path_name(self) -> str:
        """ Return the names of the units from the institution to this one, e.g. 'Universidad de
        Costa Rica › Facultad de Ingeniería' """
        return ' › '.join(unit.name for unit in self.path())

    def place_name(self) -> str:
        """ Return the names of the units between the institution and this one, which tell it from
        others with its name, e.g. 'Facultad de Ingeniería', or an empty text without them """
        return ' › '.join(unit.name for unit in self.path()[1:-1])

    def short_place(self) -> str:
        """ Return the short names of the units that contain this one, from the institution, e.g.
        'UCR › FI', or an empty text for an institution """
        return ' › '.join(unit.short_name() for unit in self.path()[:-1])

    def own_campus(self) -> tuple:
        """ Return the name and code of the campus of the unit, the ones of the nearest unit that
        contains it if it has none, or an empty name and 0 without any """
        return next(((unit.campus, unit.campus_code) for unit in reversed(self.path())
            if unit.campus or unit.campus_code), ('', 0))

    def values(self) -> dict:
        """ Return the fields of the unit for the activity log, with its head by their username """
        return { 'name': self.name, 'acronym': self.acronym,
            'institution_type': self.institution_type, 'code': self.code,
            'course_prefixes': self.course_prefixes, 'campus': self.campus,
            'campus_code': self.campus_code, 'parent_id': self.parent_id,
            'head': self.head and self.head.username, 'website': self.website,
            'logo_url': self.logo_url, 'logo_guid': self.logo_guid,
            'coordinators_see_grades': self.coordinators_see_grades,
            'email_domains': self.email_domains() }

class InstitutionDomain(db.Model):
    """ A domain of the emails that an institution gives to its people, e.g. ucr.ac.cr, which its
    single sign-on providers prove (units/institution_domain.py). The ones inside it, e.g.
    ecci.ucr.ac.cr, are other domains """
    __tablename__ = 'institution_domains'
    __table_args__ = (db.CheckConstraint("domain <> '' AND domain = lower(domain)",
        name='institution_domains_domain_check'),)
    id = db.Column(db.Integer, primary_key=True)
    # Deleting the institution deletes its domains
    institution_id = db.Column(db.Integer, db.ForeignKey('academic_units.id', ondelete='CASCADE'),
        nullable=False, index=True)
    # In lowercase, without the at sign. Of a single institution
    domain = db.Column(db.String(MAX_DOMAIN_LENGTH), unique=True, nullable=False)
    institution = db.relationship(AcademicUnit, back_populates='domains')

db.Index('academic_units_name_key', db.func.coalesce(AcademicUnit.parent_id, 0),
    db.func.lower(AcademicUnit.name), unique=True)

class UnitRow(typing.NamedTuple):
    """ A unit in the tree of its institution """
    unit: AcademicUnit
    # Its level in the tree, 0 for the institution
    level: int

def has_same_name(name: str, parent_id: int | None, unit_id: int = None) -> bool:
    """ Return whether a unit inside the one of the given id, or an institution without it, has the
    name, without regard to case, other than the unit of the last id, which is changing """
    same_name = db.select(AcademicUnit.id).where(AcademicUnit.parent_id.is_(None)
        if parent_id is None else AcademicUnit.parent_id == parent_id,
        db.func.lower(AcademicUnit.name) == db.func.lower(name))
    if unit_id is not None:
        same_name = same_name.where(AcademicUnit.id != unit_id)
    return db.session.scalar(same_name.limit(1)) is not None

def institutions() -> list:
    """ Return the institutions, the units without parent, by their names """
    return db.session.scalars(db.select(AcademicUnit).where(AcademicUnit.parent_id.is_(None))
        .order_by(db.func.lower(AcademicUnit.name), AcademicUnit.id)).all()

def unit_counts(institution_id: int = None) -> dict:
    """ Return the number of units inside each institution, or only the one of the given id, at any
    level, as {institution id: number}, counted by the database, since every visitor may see the
    list of institutions """
    first = db.select(AcademicUnit.id, AcademicUnit.id.label('institution_id')).where(
        AcademicUnit.parent_id.is_(None))
    if institution_id is not None:
        first = first.where(AcademicUnit.id == institution_id)
    tree = first.cte('tree', recursive=True)
    tree = tree.union_all(db.select(AcademicUnit.id, tree.c.institution_id)
        .join(tree, AcademicUnit.parent_id == tree.c.id))
    return dict(db.session.execute(db.select(tree.c.institution_id, db.func.count() - 1)
        .group_by(tree.c.institution_id)).all())

def tree_rows(institution: AcademicUnit, children: dict) -> list:
    """ Return the rows (UnitRow) of the units of an institution, each unit followed by the ones
    inside it, from the units inside each one, as {unit id: [units, in order]} """
    rows, pending = [], [UnitRow(institution, 0)]
    while pending:
        row = pending.pop()
        rows.append(row)
        pending.extend(UnitRow(unit, row.level + 1)
            for unit in reversed(children.get(row.unit.id, ())))
    return rows

def unit_trees() -> list:
    """ Return the units of each institution, as a list of UnitRow where each unit is followed by
    the ones inside it, both the institutions and the units of each parent by their names """
    children = collections.defaultdict(list)
    for unit in db.session.scalars(db.select(AcademicUnit).order_by(
            db.func.lower(AcademicUnit.name), AcademicUnit.id)):
        children[unit.parent_id].append(unit)
    return [tree_rows(institution, children) for institution in children[None]]

def unit_tree(institution: AcademicUnit) -> list:
    """ Return the units of the given institution, as unit_trees() does, reading only its units,
    with a query for each level (MAX_LEVELS at most) """
    children, parent_ids = collections.defaultdict(list), [institution.id]
    while parent_ids:
        units = db.session.scalars(db.select(AcademicUnit)
            .where(AcademicUnit.parent_id.in_(parent_ids))
            .order_by(db.func.lower(AcademicUnit.name), AcademicUnit.id)).all()
        for unit in units:
            children[unit.parent_id].append(unit)
        parent_ids = [unit.id for unit in units]
    return tree_rows(institution, children)

def prefix_units(institution: AcademicUnit) -> dict:
    """ Return the units of the institution, also itself, by the prefixes of the codes of the
    courses that they teach, as {prefix: unit} """
    return { prefix: row.unit for row in unit_tree(institution)
        for prefix in row.unit.course_prefixes }

def code_units(institution: AcademicUnit) -> dict:
    """ Return the units of the institution, also itself, by their codes in lower case, since two
    codes that only differ in it are the same, as {code: unit}, without the ones that have none """
    return { row.unit.code.lower(): row.unit for row in unit_tree(institution) if row.unit.code }

def unit_choices(rows: list) -> list:
    """ Return the options of a list of units from their rows (UnitRow), as (id, name), with the
    names of the units inside others indented """
    return [(str(row.unit.id), f'{LEVEL_INDENT * row.level}{row.unit.full_name()}')
        for row in rows]

def branch(rows: list, unit: AcademicUnit) -> list:
    """ Return the rows of the unit and of the ones inside it, from the rows of its institution """
    start = next(index for index, row in enumerate(rows) if row.unit.id == unit.id)
    end = next((index for index in range(start + 1, len(rows))
        if rows[index].level <= rows[start].level), len(rows))
    return rows[start:end]

def lock_units():
    """ Make the other requests that change the units wait until this one ends, so two changes at
    the same time never leave a unit inside itself nor a tree beyond its limits, which each one
    checks with the units that it reads. Reading the units, and storing the sections that they
    offer, do not wait """
    db.session.execute(sqlalchemy.text('LOCK TABLE academic_units IN SHARE ROW EXCLUSIVE MODE'))

def is_head(user_id: int) -> bool:
    """ Return whether the user of the given id heads a unit """
    return db.session.scalar(db.select(AcademicUnit.id).where(AcademicUnit.head_id == user_id)
        .limit(1)) is not None

def update_staff(users: list) -> list:
    """ Give the staff role to the given users who head a unit, and take it from the ones who do
    not, after a change of the heads. Return the changes as [(username, old roles, new roles)], for
    log_staff() after the commit """
    changes = []
    for user in users:
        roles = set(user.roles) - { HEAD_ROLE }
        if is_head(user.id):
            roles.add(HEAD_ROLE)
        # Users without roles are students, as in the form of a user
        new_roles = sorted_roles(roles) or ['student']
        if new_roles != user.roles:
            changes.append((user.username, user.roles, new_roles))
            user.roles = new_roles
    return changes

def log_staff(changes: list):
    """ Log the changes of update_staff(), as the ones of the form of a user """
    for username, old_roles, new_roles in changes:
        log_event('user_update', { 'username': username,
            'changes': { 'roles': [old_roles, new_roles] } })
