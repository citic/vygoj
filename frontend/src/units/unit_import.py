""" The import of the organization of an institution, or of several ones, from a file
(units/unit_file.py): the units of the file that are new, and the ones that exist, which the import
never changes nor deletes, so a file may be imported again with more units. A file with any error
imports nothing. See "Import of units" in design/readme.adoc """
import collections
import dataclasses

from flask_babel import gettext

from activity_log import log_event
from data_table import fold
from db import db
from forms import is_website
from table_file import option_values
from units.academic_unit import (INSTITUTION_TYPES, MAX_ACRONYM_LENGTH, MAX_LEVELS,
    MAX_NAME_LENGTH, MAX_UNIT_CODE_LENGTH, MAX_UNITS, MAX_WEBSITE_LENGTH, AcademicUnit, unit_tree,
    unit_trees)
from units.unit_file import UnitEntry
from units.unit_logo import is_logo_url

@dataclasses.dataclass(eq=False)
class ImportRow:
    """ A unit in the tree that the import leaves """
    # Its level in the tree of its institution, 0 for the institution
    level: int
    # The unit of the database, or the new one, which is stored only when the import is confirmed
    unit: AcademicUnit
    # The row of the unit that contains it, or None for an institution
    parent: 'ImportRow | None'
    is_new: bool

class UnitImport:
    """ What the units of a file change in an institution, or in the list of institutions """

    def __init__(self, entries: list, institution: AcademicUnit | None):
        """ Compare the entries (read_units()) with the units of the institution, where the ones
        without parent go, or with the ones of every institution without it: they are institutions
        then """
        self.entries = entries
        self.institution = institution
        self.types = option_values(INSTITUTION_TYPES)
        # The units that the file has, or that contain them, as ImportRow, each one followed by the
        # ones inside it, in the order of the file
        self.rows = []
        trees = [unit_tree(institution)] if institution else unit_trees()
        # The units of the database by their place and their name, as the index
        # academic_units_name_key, by their acronym or name, and their levels, and how many units
        # each institution has, by the row of the institution or its id
        self.places = {}
        self.known = collections.defaultdict(list)
        self.levels = {}
        self.counts = collections.Counter()
        # The places and names of the entries checked before, and the codes of the units of each
        # institution, by the row of the institution or its id, and the code in lower case
        self.seen, self.codes = set(), set()
        for tree in trees:
            for unit, level in tree:
                self.places[unit.parent_id, unit.name.lower()] = unit
                self.levels[unit.id] = level
                self.add_known(self.known, unit)
                if unit.code:
                    self.codes.add((tree[0].unit.id, unit.code.lower()))
            self.counts[tree[0].unit.id] = len(tree)
        self.build(self.link_parents())

    @staticmethod
    def add_known(known: dict, unit):
        """ Add the unit (AcademicUnit or UnitEntry) to the ones found by acronym or name """
        for key in (('acronym', unit.acronym), ('name', unit.name)):
            if key[1]:
                known[key[0], key[1].lower()].append(unit)

    @property
    def errors(self) -> list:
        """ Return the errors of the file, as the rows of table_report of macros.html """
        return [(entry.line, entry.name, 'rejected', entry.error) for entry in self.entries
            if entry.error]

    @property
    def new_rows(self) -> list:
        """ Return the rows of the units that the import adds """
        return [row for row in self.rows if row.is_new]

    # Parents --------------------------------------------------------------------------------------

    def link_parents(self) -> dict:
        """ Find the unit that contains each entry of a table by its name. Return the entries that
        no other one contains, by the id of the unit of the database where they go, or None for
        the first level of the tree """
        known = collections.defaultdict(list)
        for entry in self.entries:
            self.add_known(known, entry)
        tops = collections.defaultdict(list)
        for entry in self.entries:
            place = self.institution
            if entry.parent_name:
                found = self.find_parent(entry, known)
                if isinstance(found, UnitEntry):
                    entry.parent = found
                elif found:
                    place = found
            if entry.parent is None:
                tops[place and place.id].append(entry)
        return tops

    def find_parent(self, entry: UnitEntry, known: dict):
        """ Return the unit whose acronym, or else whose name, is the parent of the entry of a
        table: another entry of the file, or else a unit of the database. None, with the error in
        the entry, if there is none or if there are several ones """
        name = entry.parent_name.lower()
        for units in (known, self.known):
            for key in ('acronym', 'name'):
                found = units.get((key, name), ())
                if len(found) > 1:
                    entry.error = entry.error or gettext('several units have the name or acronym'
                        ' %(parent)s: write one that only its parent has',
                        parent=entry.parent_name)
                    return None
                if found:
                    return found[0]
        entry.error = entry.error or gettext('no unit has the name or acronym %(parent)s',
            parent=entry.parent_name)
        return None

    # Tree -----------------------------------------------------------------------------------------

    def build(self, tops: dict):
        """ Make the rows of the tree from its first entries (link_parents()), checking each one.
        The entries that the walk never reaches are inside themselves """
        children = collections.defaultdict(list)
        for entry in self.entries:
            if entry.parent:
                children[entry.parent].append(entry)
        reached = set()
        for unit_id, entries in tops.items():
            place = self.add_place(unit_id)
            pending = [(entry, place) for entry in reversed(entries)]
            while pending:
                entry, parent = pending.pop()
                reached.add(entry)
                row = self.add_row(entry, parent)
                pending.extend((child, row) for child in reversed(children[entry]))
        for entry in self.entries:
            if entry not in reached:
                entry.error = entry.error or gettext('it is inside itself')

    def add_place(self, unit_id: int | None) -> ImportRow | None:
        """ Add the row of the unit of the database where entries go, and return it, or None for the
        list of institutions """
        if unit_id is None:
            return None
        row = ImportRow(self.levels[unit_id], AcademicUnit.find(unit_id), None, False)
        self.rows.append(row)
        return row

    def add_row(self, entry: UnitEntry, parent: ImportRow | None) -> ImportRow:
        """ Add the row of the entry inside the one of its parent, and return it: the unit of the
        database that has its name in that place, or else a new one, checked """
        # The institution itself may be the first unit of its file
        if (parent and self.institution and parent.unit is self.institution
                and entry.parent is None and self.is_institution(entry)):
            return parent
        name = entry.name.lower()
        unit = (self.places.get((parent and parent.unit.id, name))
            if parent is None or not parent.is_new else None)
        row = ImportRow(parent.level + 1 if parent else 0, unit or AcademicUnit(name=entry.name,
            acronym=entry.acronym or None, code=entry.code or None,
            institution_type=self.types.get(fold(entry.institution_type)),
            website=entry.website or None, logo_url=entry.logo_url or None), parent, unit is None)
        entry.error = entry.error or self.check(entry, row)
        self.rows.append(row)
        return row

    def is_institution(self, entry: UnitEntry) -> bool:
        """ Return whether the entry is the institution of the import, by its name """
        return entry.name.lower() == self.institution.name.lower()

    def check(self, entry: UnitEntry, row: ImportRow) -> str:
        """ Return why the entry of the row cannot be imported, or an empty text """
        # Two entries with the same name in the same place, new or not
        place = (row.parent and (row.parent if row.parent.is_new else row.parent.unit.id),
            entry.name.lower())
        repeated = place in self.seen
        self.seen.add(place)
        if repeated:
            return gettext('the file has another unit with this name in the same place')
        return (check_values(entry) or self.check_type(entry, row) or self.check_room(row)
            or self.check_code(row)) if row.is_new else ''

    @staticmethod
    def check_type(entry: UnitEntry, row: ImportRow) -> str:
        """ Return why the unit of the row cannot have the type of its entry, or an empty text """
        if not entry.institution_type:
            return ''
        if row.parent:
            return gettext('only an institution has a type')
        return '' if row.unit.institution_type else gettext('its type is none of these ones:'
            ' %(types)s', types=', '.join(map(str, INSTITUTION_TYPES.values())))

    @staticmethod
    def find_institution(row: ImportRow) -> 'ImportRow | int':
        """ Return the institution of the row: its own row if it is new, or else its id """
        while row.parent:
            row = row.parent
        return row if row.is_new else row.unit.institution().id

    def check_code(self, row: ImportRow) -> str:
        """ Return why the unit of the row cannot have its code, or an empty text """
        if not row.unit.code:
            return ''
        key = self.find_institution(row), row.unit.code.lower()
        if key in self.codes:
            return gettext('another unit of the institution has the code %(code)s',
                code=row.unit.code)
        self.codes.add(key)
        return ''

    def check_room(self, row: ImportRow) -> str:
        """ Return why the institution of the row has no room for it, or an empty text """
        if row.level >= MAX_LEVELS:
            return gettext('the units of an institution have at most %(levels)d levels',
                levels=MAX_LEVELS)
        institution = self.find_institution(row)
        self.counts[institution] += 1
        if self.counts[institution] > MAX_UNITS:
            return gettext('an institution has at most %(count)d units', count=MAX_UNITS)
        return ''

    # Changes --------------------------------------------------------------------------------------

    def store(self):
        """ Add the new units to the database, and log them. The units must be locked
        (lock_units()) since they were compared, and the file must have no errors """
        for row in self.new_rows:
            row.unit.parent = row.parent and row.parent.unit
            db.session.add(row.unit)
        db.session.commit()
        for row in self.new_rows:
            log_event('academic_unit', { 'action': 'add', 'source': 'import',
                'unit_id': row.unit.id, **row.unit.values() })

def check_lengths(entry: UnitEntry) -> str:
    """ Return which one of the name, acronym, and code of the entry is too long, or an empty
    text """
    if len(entry.name) > MAX_NAME_LENGTH:
        return gettext('its name has more than %(count)d characters', count=MAX_NAME_LENGTH)
    if len(entry.acronym) > MAX_ACRONYM_LENGTH:
        return gettext('its acronym has more than %(count)d characters', count=MAX_ACRONYM_LENGTH)
    if len(entry.code) > MAX_UNIT_CODE_LENGTH:
        return gettext('its code has more than %(count)d characters', count=MAX_UNIT_CODE_LENGTH)
    return ''

def check_values(entry: UnitEntry) -> str:
    """ Return why the texts of the entry are not valid for a unit, or an empty text, by the rules
    of the form of a unit (units/unit_form.py) """
    if not any(char.isalnum() for char in entry.name):
        return gettext('it has no name')
    too_long = check_lengths(entry)
    if too_long:
        return too_long
    if entry.website and (len(entry.website) > MAX_WEBSITE_LENGTH
            or not is_website(entry.website)):
        return gettext('its website is not an address that starts with https://')
    if entry.logo_url and not is_logo_url(entry.logo_url):
        return gettext('its logo is not the address of an image, which starts with https://, in a'
            ' server of MEDIA_HOSTS of config.py')
    return ''
