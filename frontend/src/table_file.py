""" The files with tables that users send, saved by a spreadsheet as CSV or TSV: the users that an
administrator imports (admin.py) and the list of students of a section (courses/class_list.py) """

# Largest file, in bytes
MAX_FILE_SIZE = 2**20
# Separators of the cells: the commas of a CSV file, the tabs of a TSV file, or the semicolons of
# the CSV files of the spreadsheets in Spanish
DELIMITERS = ',;\t'

def read_table_file(file, encodings: tuple = ('utf-8-sig',)) -> str:
    """ Return the text of the file of a request (a FileStorage, or None if it has none), in the
    first of the given encodings that reads it. Raise ValueError if the file is empty, too large, or
    not a text: the ones with null characters, e.g. a workbook of a spreadsheet, are not """
    # A larger file is not read whole, so it cannot fill the memory of the server
    data = file.read(MAX_FILE_SIZE + 1) if file else b''
    if not data or len(data) > MAX_FILE_SIZE or b'\0' in data:
        raise ValueError('empty, too large, or not a text')
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError('unknown encoding')
