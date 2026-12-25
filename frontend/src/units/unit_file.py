""" The file with the organization of an institution that an administrator imports
(units/unit_import.py), in one of two formats:

- An outline: a text with a unit per line, whose indentation, with spaces or tabs, tells the unit
  that contains it, the last one before it with less indentation. Its acronym, if any, ends the
  line in parentheses or after a colon:

    Facultad de Ingeniería (FI)
        Escuela de Ingeniería Eléctrica (EIE)
        Escuela de Ingeniería Química: EIQ

- A table: a CSV or TSV file whose first line has the names of its columns (COLUMNS). The parent
  column has the acronym or the name of the unit that contains each one, or nothing, and the units
  may be in any order.

The file is untrusted. What it says of each unit is not checked here, but with the units that the
database has. See "Import of units" in design/readme.adoc """
import csv
import dataclasses
import io
import re

from flask_babel import gettext

from forms import clean_line
from table_file import DELIMITERS
from units.academic_unit import MAX_ACRONYM_LENGTH, MAX_UNITS

# Largest file, in bytes, enough for MAX_UNITS units. The confirmation sends its text again in a
# field, which Flask bounds to 500 kB (MAX_FORM_MEMORY_SIZE), and a letter of a file that is not in
# UTF-8 may take twice its bytes there
MAX_IMPORT_SIZE = 200_000
# Encodings of the file: UTF-8, or else the one of the CSV files of Excel in Windows
ENCODINGS = ('utf-8-sig', 'cp1252')
# Columns of a table. name and parent are required
COLUMNS = ('name', 'parent', 'acronym', 'website', 'logo')
REQUIRED_COLUMNS = {'name', 'parent'}
# Ends of the names of the files with a table. Other files are outlines, unless their first line has
# the required columns
TABLE_EXTENSIONS = ('.csv', '.tsv')
# Most characters of the first line of a table
MAX_HEADER_LENGTH = 1000
# Spaces of indentation that a tab counts as
TAB_SIZE = 4
# The name of a unit in an outline, and its acronym, a word in parentheses or after a colon. Longer
# texts, or of several words, are a part of the name, e.g. Sede de Occidente (San Ramón)
ACRONYM_PATTERN = re.compile(r'(?P<name>.*[^\s:])\s*(?:\((?P<inside>[^()\s]{1,%(length)d})\)|'
    r':\s*(?P<after>[^():\s]{1,%(length)d}))' % { 'length': MAX_ACRONYM_LENGTH })

class UnitFileError(ValueError):
    """ A file that cannot be read as the units of an institution. Its message is for the user """

@dataclasses.dataclass(eq=False)
class UnitEntry: # pylint: disable=too-many-instance-attributes
    """ A unit of the file """
    # The number of its line
    line: int
    name: str
    acronym: str = ''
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
    Raise UnitFileError if it has no units, too many, or a table without the required columns """
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    is_table = filename.lower().endswith(TABLE_EXTENSIONS) or REQUIRED_COLUMNS <= set(
        column_names(text.partition('\n')[0]))
    entries = read_table(text) if is_table else read_outline(text)
    if not entries:
        raise UnitFileError(gettext('The file has no units.'))
    if len(entries) > MAX_UNITS:
        raise UnitFileError(gettext('The file has more than %(count)d units.', count=MAX_UNITS))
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

def column_names(line: str) -> list:
    """ Return the names of the columns of the first line of a table, or an empty list if it has no
    separators """
    if len(line) > MAX_HEADER_LENGTH:
        return []
    try:
        delimiter = csv.Sniffer().sniff(line, DELIMITERS).delimiter
        return [name.strip().lower() for name in next(csv.reader([line], delimiter=delimiter))]
    except (csv.Error, StopIteration):
        return []

def read_table(text: str) -> list:
    """ Return the units of a table, without their parents, which are found by their parent_name """
    header, _, body = text.partition('\n')
    columns = column_names(header)
    if (not REQUIRED_COLUMNS <= set(columns) or set(columns) - set(COLUMNS)
            or len(set(columns)) < len(columns)):
        raise UnitFileError(gettext('The first line of the table must have the names of its'
            ' columns: name and parent, and optionally %(columns)s.',
            columns=', '.join(COLUMNS[2:])))
    delimiter = csv.Sniffer().sniff(header, DELIMITERS).delimiter
    rows = csv.DictReader(io.StringIO(body), fieldnames=columns, delimiter=delimiter,
        skipinitialspace=True, strict=True)
    entries = []
    try:
        for row in rows:
            extra = row.pop(None, None)
            values = { column: clean_line(value) for column, value in row.items() }
            if not any(values.values()):
                continue
            # The header is not among the lines that the reader counts
            entries.append(UnitEntry(rows.line_num + 1, values['name'],
                values.get('acronym', ''), values.get('website', ''), values.get('logo', ''),
                parent_name=values['parent'],
                error=gettext('it has more cells than columns') if any(extra or ()) else ''))
            if len(entries) > MAX_UNITS:
                break
    except csv.Error as error:
        raise UnitFileError(gettext('The table cannot be read, e.g. because its quotes are not'
            ' closed.')) from error
    return entries
