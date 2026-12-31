""" The files with tables that users send, saved by a spreadsheet as CSV or TSV: the users that an
administrator imports (admin.py), the list of students of a section (courses/class_list.py), the
academic units of an institution (units/unit_file.py), which may be a text too, the courses of a
study plan (degrees/plan_import.py), its students (students/student_import.py), and the sections of
an offer (offers/section_import.py). The last four are reviewed: the user sees what the file changes
before it does """
import csv
import dataclasses
import io

import flask
from flask_babel import force_locale, gettext

from data_table import fold
from forms import clean_line
from users import LANGUAGES

# Largest file, in bytes
MAX_FILE_SIZE = 2**20
# Largest file that the user reviews before its import. The confirmation sends its text again in a
# field, which Flask bounds to 500 kB (MAX_FORM_MEMORY_SIZE), and a letter of a file that is not in
# UTF-8 may take twice its bytes there
MAX_REVIEWED_SIZE = 200_000
# Encodings of the files of spreadsheets: UTF-8, or else the one of the CSV files of Excel in
# Windows
ENCODINGS = ('utf-8-sig', 'cp1252')
# Most characters of the first line of a table
MAX_HEADER_LENGTH = 1000
# Separators of the cells: the commas of a CSV file, the tabs of a TSV file, or the semicolons of
# the CSV files of the spreadsheets in Spanish
DELIMITERS = ',;\t'

class TableFileError(ValueError):
    """ A file that cannot be imported. Its message is for the user """

@dataclasses.dataclass
class TableRow:
    """ A row of a table """
    # The number of its line, the last one if it has several
    line: int
    # Its cells, as {column: text}, without the spaces around them
    values: dict
    # Why it cannot be read, or an empty text
    error: str = ''

def read_table_file(file, encodings: tuple = ('utf-8-sig',), max_size: int = MAX_FILE_SIZE) -> str:
    """ Return the text of the file of a request (a FileStorage, or None if it has none), in the
    first of the given encodings that reads it. Raise ValueError if the file is empty, too large, or
    not a text: the ones with null characters, e.g. a workbook of a spreadsheet, are not """
    # A larger file is not read whole, so it cannot fill the memory of the server
    data = file.read(max_size + 1) if file else b''
    if not data or len(data) > max_size or b'\0' in data:
        raise ValueError('empty, too large, or not a text')
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError('unknown encoding')

def sent_text(field: str) -> tuple:
    """ Return the text and the name of the file of the form that imports it, in the given field, or
    the text that the page of its review sent again when the user confirmed it (review_form and
    confirm_form of macros.html). Raise TableFileError if it is not a text """
    if is_confirmed():
        return flask.request.form.get('text', ''), ''
    file = flask.request.files.get(field)
    try:
        return read_table_file(file, ENCODINGS, MAX_REVIEWED_SIZE), file.filename or ''
    except ValueError as error:
        raise TableFileError(gettext('The file must be a text, CSV, or TSV file of up to'
            ' %(size)d kB. Save the workbooks of a spreadsheet as CSV.',
            size=MAX_REVIEWED_SIZE // 1000)) from error

def is_confirmed() -> bool:
    """ Return whether the user confirmed the import after its review """
    return flask.request.form.get('confirm') == '1'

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

def read_rows(text: str, required: tuple, optional: tuple):
    """ Yield the rows (TableRow) of a table whose first line has the names of its columns, all the
    required ones and maybe the optional ones, in any order, without the empty rows. Raise
    TableFileError if it has other columns, or if it cannot be read """
    header, _, body = text.replace('\r\n', '\n').replace('\r', '\n').partition('\n')
    columns = column_names(header)
    if (not set(required) <= set(columns) <= { *required, *optional }
            or len(set(columns)) < len(columns)):
        raise TableFileError(gettext('The first line of the table must have the names of its'
            ' columns: %(required)s, and optionally %(optional)s.',
            required=', '.join(required), optional=', '.join(optional)))
    delimiter = csv.Sniffer().sniff(header, DELIMITERS).delimiter
    rows = csv.DictReader(io.StringIO(body), fieldnames=columns, delimiter=delimiter,
        skipinitialspace=True, strict=True)
    try:
        for row in rows:
            extra = row.pop(None, None)
            values = { column: clean_line(value) for column, value in row.items() }
            if any(values.values()):
                # The header is not among the lines that the reader counts
                yield TableRow(rows.line_num + 1, values,
                    gettext('it has more cells than columns') if any(extra or ()) else '')
    except csv.Error as error:
        raise TableFileError(gettext('The table cannot be read, e.g. because its quotes are not'
            ' closed.')) from error

def option_values(options: dict) -> dict:
    """ Return the values of the options of a column, given as {value: name}, by their values and by
    their names in any language of the interface, folded (fold()), since a file may come from a user
    of another language """
    values = { value: value for value in options }
    for language in LANGUAGES:
        with force_locale(language):
            values.update({ fold(str(name)): value for value, name in options.items() })
    return values
