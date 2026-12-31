""" The file with the organization of an institution that an administrator imports
(units/unit_import.py), in one of two formats:

- An outline: a text with a unit per line, whose indentation, with spaces or tabs, tells the unit
  that contains it, the last one before it with less indentation. Its acronym, if any, ends the
  line in parentheses or after a colon:

    Facultad de Ingeniería (FI)
        Escuela de Ingeniería Eléctrica (EIE)
        Escuela de Ingeniería Química: EIQ

- A table: a CSV or TSV file whose first line has the names of its columns. The parent
  column has the acronym or the name of the unit that contains each one, or nothing, and the units
  may be in any order.

The file is untrusted. What it says of each unit is not checked here, but with the units that the
database has. See "Import of units" in design/readme.adoc """
import dataclasses
import itertools
import re

from flask_babel import gettext

from forms import clean_line
from table_file import TableFileError, column_names, read_rows
from units.academic_unit import MAX_ACRONYM_LENGTH, MAX_UNITS

# Columns of a table
REQUIRED_COLUMNS = ('name', 'parent')
OPTIONAL_COLUMNS = ('acronym', 'institution_type', 'code', 'website', 'logo')
# Ends of the names of the files with a table. Other files are outlines, unless their first line has
# the required columns
TABLE_EXTENSIONS = ('.csv', '.tsv')
# Spaces of indentation that a tab counts as
TAB_SIZE = 4
# The name of a unit in an outline, and its acronym, a word in parentheses or after a colon. Longer
# texts, or of several words, are a part of the name, e.g. Sede de Occidente (San Ramón)
ACRONYM_PATTERN = re.compile(r'(?P<name>.*[^\s:])\s*(?:\((?P<inside>[^()\s]{1,%(length)d})\)|'
    r':\s*(?P<after>[^():\s]{1,%(length)d}))' % { 'length': MAX_ACRONYM_LENGTH })

@dataclasses.dataclass(eq=False)
class UnitEntry: # pylint: disable=too-many-instance-attributes
    """ A unit of the file """
    # The number of its line
    line: int
    name: str
    acronym: str = ''
    # A type of INSTITUTION_TYPES, by its value or its name, only of an institution
    institution_type: str = ''
    code: str = ''
    website: str = ''
    logo_url: str = ''
    # The entry that contains it, or None. The one of a table is found by parent_name, the name or
    # the acronym of a unit of the file or of the database
    parent: 'UnitEntry | None' = None
    parent_name: str = ''
    # Why it cannot be imported, or an empty text
    error: str = ''

def read_units(text: str, filename: str = '') -> list:
    """ Return the units of the text of a file, as a list of UnitEntry in the order of its lines.
    Raise TableFileError if it has no units, too many, or a table without the required columns """
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    is_table = filename.lower().endswith(TABLE_EXTENSIONS) or set(REQUIRED_COLUMNS) <= set(
        column_names(text.partition('\n')[0]))
    entries = read_table(text) if is_table else read_outline(text)
    if not entries:
        raise TableFileError(gettext('The file has no units.'))
    if len(entries) > MAX_UNITS:
        raise TableFileError(gettext('The file has more than %(count)d units.', count=MAX_UNITS))
    return entries

def read_outline(text: str) -> list:
    """ Return the units of an outline, each one after the one that contains it """
    entries = []
    # The units that contain the current line, from the outermost one, with their indentation
    path = []
    for number, line in enumerate(text.splitlines(), 1):
        name = clean_line(line)
        if not name:
            continue
        match = ACRONYM_PATTERN.fullmatch(name)
        entry = UnitEntry(number, match['name'] if match else name,
            (match['inside'] or match['after']) if match else '')
        spaces = line.expandtabs(TAB_SIZE)
        indent = len(spaces) - len(spaces.lstrip())
        goes_back = bool(path) and path[-1][0] > indent
        while path and path[-1][0] > indent:
            path.pop()
        if path and path[-1][0] == indent:
            path.pop()
        elif goes_back:
            entry.error = gettext('its indentation is not the one of any unit before it')
        entry.parent = path[-1][1] if path else None
        path.append((indent, entry))
        entries.append(entry)
        if len(entries) > MAX_UNITS:
            break
    return entries

def read_table(text: str) -> list:
    """ Return the units of a table, without their parents, which are found by their parent_name """
    return [UnitEntry(row.line, row.values['name'], row.values.get('acronym', ''),
        row.values.get('institution_type', ''), row.values.get('code', ''),
        row.values.get('website', ''), row.values.get('logo', ''),
        parent_name=row.values['parent'], error=row.error)
        for row in itertools.islice(read_rows(text, REQUIRED_COLUMNS, OPTIONAL_COLUMNS),
            MAX_UNITS + 1)]
