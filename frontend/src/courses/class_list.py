""" The list of students that a professor adds to a section (#93): the class list of their
institution, saved by a spreadsheet as CSV or TSV or copied from its cells, or only the emails of
the students. The columns are found by their names, and the others are ignored, so professors do not
have to prepare the file. In the lists of the University of Costa Rica, the type of enrollment of a
student is in a row of its own before theirs, and there are empty rows and rows with only another
student code. See "Students of a section" in design/readme.adoc """
import csv
import dataclasses
import io
import itertools
import re

from data_table import fold
from table_file import DELIMITERS
from users import MAX_FULLNAME_LENGTH, title_name

# Names of the columns that are read, in lowercase and without accents, the preferred ones first
COLUMNS = {
    'email': ('correo institucional', 'institutional email', 'correo electronico',
        'direccion de correo', 'email address', 'correo', 'email', 'e-mail'),
    'fullname': ('nombre completo', 'nombre', 'full name', 'fullname', 'name', 'estudiante',
        'student'),
    'enrollment_type': ('tipo matricula', 'tipo de matricula', 'enrollment type', 'tipo', 'type'),
    'group': ('grupo', 'group', 'seccion', 'section'),
}
# The names of the columns are in one of the first rows, after the titles of the list, if any
MAX_HEADER_ROW = 20
# Most students of a list, whose rows may be more. Each one takes a few queries, so a list is added
# long before the 30 seconds that gunicorn gives to a request
MAX_STUDENTS = 500
# Longest type of enrollment, the size of its columns. Longer ones are cut
MAX_TYPE_LENGTH = 64
# The emails of a text without columns, separated by spaces, commas, semicolons, or lines, also the
# ones that a mail program copies, e.g. Ana Mora <ana.mora@example.com>. They are checked later
LISTED_EMAIL = re.compile(r'[^\s,;<>()"]*@[^\s,;<>()"]*')

@dataclasses.dataclass(frozen=True)
class ListedStudent:
    """ A student of a list, as it writes them, not checked """
    # Line of the list
    line: int
    # In lowercase, or empty without it
    email: str
    fullname: str = ''
    # Any text, e.g. of the institution: Asignado en período ordinario, Inclusión...
    enrollment_type: str = ''
    # Number of the section, or None if the list does not tell it
    group: int | None = None

class ClassListError(ValueError):
    """ A list that cannot be read: not a table, or with too many students """

def read_class_list(text: str) -> list:
    """ Return the students (ListedStudent) of the text of a list. Raise ClassListError if it cannot
    be read """
    # The lines may end as in Windows or in the old Mac OS, and null characters are not text
    text = '\n'.join(text.splitlines())
    if '\0' in text:
        raise ClassListError
    try:
        for delimiter in DELIMITERS:
            rows = csv.reader(io.StringIO(text), delimiter=delimiter)
            for header in itertools.islice(rows, MAX_HEADER_ROW):
                columns = find_columns(header)
                if 'email' in columns:
                    return bounded(table_students(rows, columns))
    except csv.Error as error:
        raise ClassListError from error
    return bounded(text_students(text))

def bounded(students) -> list:
    """ Return the list of the given students, or raise ClassListError if they are too many """
    listed = list(itertools.islice(students, MAX_STUDENTS + 1))
    if len(listed) > MAX_STUDENTS:
        raise ClassListError
    return listed

def find_columns(header: list) -> dict:
    """ Return the positions of the known columns in a row with their names, as {column: position},
    without the ones that it does not have """
    names = [' '.join(fold(name).split()) for name in header]
    positions = { column: next((names.index(alias) for alias in aliases if alias in names), None)
        for column, aliases in COLUMNS.items() }
    return { column: position for column, position in positions.items() if position is not None }

def table_students(rows, columns: dict):
    """ Yield the students of the rows of a csv.reader after the one with the names of the columns:
    a row with an email or a name is a student. The type of enrollment is in their row, or else in
    the last row before it that has one and is not of a student. Without a column of names, a text
    that is not an email is a student without it, so the professor sees the mistake """
    row_type = ''
    for row in rows:
        values = { column: ' '.join(row[position].split()) if position < len(row) else ''
            for column, position in columns.items() }
        kind = values.get('enrollment_type', '')[:MAX_TYPE_LENGTH]
        # A cell may have no email, e.g. the "S" of the lists of the University of Costa Rica
        email = values['email'].lower() if '@' in values['email'] else ''
        name = values.get('fullname', '' if email else values['email'])
        if not email and not name:
            row_type = kind or row_type
            continue
        group = values.get('group', '')
        yield ListedStudent(rows.line_num, email, title_name(name[:MAX_FULLNAME_LENGTH]),
            kind or row_type,
            # Up to 9 digits, and only decimal ones: int() rejects others, such as '²'
            int(group) if group.isdecimal() and len(group) < 10 else None)
        row_type = ''

def text_students(text: str):
    """ Yield the students of a text without the names of its columns: the ones of its emails. A
    line without emails is a student without email, so the professor sees that it was not
    understood, but not in cells copied from a spreadsheet, whose other rows are ignored """
    is_table = '\t' in text
    for number, line in enumerate(text.splitlines(), 1):
        emails = LISTED_EMAIL.findall(line)
        for email in emails:
            yield ListedStudent(number, email.lower())
        if not emails and line.strip() and not is_table:
            yield ListedStudent(number, '', line.strip()[:MAX_FULLNAME_LENGTH])
