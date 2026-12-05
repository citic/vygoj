""" Logs of events written as TSV files, which statistical software reads as tables """
import datetime
import glob
import json
import logging
import os
import re
import secrets
import tempfile

from vyg.utils import take_lock

logger = logging.getLogger(__name__)

# Text cells longer than this are truncated, so a client cannot write large rows (e.g. a long URL)
MAX_CELL_LENGTH = 256
# The data of an event is made by the server, but a problem with many test cases makes it long. A
# longer data is replaced by an error, so a row is always written with a single system call
MAX_DATA_LENGTH = 2**16
# Bytes at the end of an events file that last_event() reads: more than the longest row, whose data
# cell has up to MAX_DATA_LENGTH characters of up to 4 bytes in UTF-8, and its other cells up to
# MAX_CELL_LENGTH characters each
MAX_TAIL_BYTES = 4 * MAX_DATA_LENGTH + 2**16
# Spreadsheets run the cells that start with these characters as formulas. A username typed in the
# login could be a formula, so these cells start with an apostrophe, as spreadsheets expect
FORMULA_STARTS = ('=', '+', '-', '@')
# Name of the monthly file with the code of the runs, e.g. log-202611-code.txt
CODE_FILE_PATTERN = re.compile(r'log-[0-9]{6}-code\.txt')
# Seconds that a process waits for the lock of a code file, and seconds between its tries. A
# process holds it only while it appends the files of a solution, so it is rarely busy
CODE_LOCK_WAIT = 2
CODE_LOCK_INTERVAL = 0.01
# Year and month at the start of a time cell, e.g. 2026-11 of 2026-11-29 14:30:00.250
TIME_MONTH_PATTERN = re.compile(r'([0-9]{4})-([0-9]{2})-')
# Random bytes of the guid of an event (16 hexadecimal digits). Every page visit is an event, and
# with 64 bits, 10^8 events have two equal guids with a probability of about 3 in 10,000
GUID_BYTES = 8

class TsvLog:
    """ A log of events in a folder, with two files per month (UTC), named by the month and the
    kind of the log (events in the frontend, runs in the backend):

        log-202611-events.tsv   # one row per event of November 2026; the first row has the columns
        log-202611-code.txt     # the files of the solutions of the runs, one after the other

    Rows have fixed columns, and a data column with the other fields of each event as JSON, so new
    kinds of events add fields, not columns. Cells never contain tabs or new lines, so each event
    is one row. The code file has no separators: the data of each run tells where its files are
    (src, see append_code()), so the log has two files per month, whatever the number of runs.
    Several processes (e.g. gunicorn workers) may write the same log: each row is appended in a
    single system call, the file of a new month is created with its columns atomically, and the
    files of a solution are appended while holding the lock of the code file. Files are readable
    only by the user of the server, because they have personal data """

    def __init__(self, folder: str, columns: tuple, kind: str = 'events'):
        """ A log in the given folder, with the given columns, and files named by its kind """
        self.folder = folder
        self.columns = columns
        self.kind = kind

    # Writing --------------------------------------------------------------------------------------

    def write(self, row: dict, when: datetime.datetime = None):
        """ Append the row, a dictionary of cells named by the columns, to the file of the month of
        when, the moment of the event (now by default), which also fills the time cell. The guid
        is filled unless given, and the data dictionary is written as JSON. A failure to write is
        logged, it never stops the server """
        when = when or TsvLog.now()
        row = { **row, 'time': TsvLog.format_time(when),
            'guid': row.get('guid') or TsvLog.new_guid(),
            'data': TsvLog.format_data(row.get('data')) }
        line = '\t'.join(TsvLog.format_cell(row.get(column), column)
            for column in self.columns) + '\n'
        try:
            self._append_line(self._month_path(when), line)
        except OSError:
            logger.exception('could not write the %s event in the log %s', row.get('event'),
                self.folder)

    def append_code(self, files: dict, when: datetime.datetime) -> list | None:
        """ Append the files of a solution ({name: code}, in the order of the tabs of the editor)
        in UTF-8 to the code file of the month of when, the moment of its event, and return where
        each one is, for the data of the event (src): [{name, start, size}], with the offset of its
        first byte in the code file and its number of bytes. The caller checks the files first
        (vyg.solution_files_error()). Return None if the code could not be appended: the failure
        is logged, it never stops the run. The event is written after its code, so the files that
        a logged src points to are complete, and readers do not need the lock """
        path = self._code_path(TsvLog.month(when))
        try:
            blobs = [(name, code.encode('utf-8')) for name, code in files.items()]
            os.makedirs(self.folder, exist_ok=True)
            descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW,
                0o600)
        except (OSError, UnicodeError):
            logger.exception('could not open the code file %s', path)
            return None
        try:
            # The lock keeps the code of other processes out of the middle of a solution, and the
            # size of the file is the offset of its first byte
            if not take_lock(descriptor, CODE_LOCK_WAIT, CODE_LOCK_INTERVAL):
                logger.error('the code file %s stayed locked for %d seconds', path,
                    CODE_LOCK_WAIT)
                return None
            return TsvLog._append_files(descriptor, blobs)
        except OSError:
            logger.exception('could not append code to %s', path)
            return None
        finally:
            # Closing the file releases its lock
            os.close(descriptor)

    @staticmethod
    def _append_files(descriptor: int, blobs: list) -> list:
        """ Append the files [(name, bytes)] to the locked code file and return their src. If a
        write fails (e.g. the disk is full), the bytes appended are removed, so the file only has
        the code of logged events, and the error is raised """
        base = start = os.fstat(descriptor).st_size
        src = []
        try:
            for name, blob in blobs:
                TsvLog._write_all(descriptor, blob)
                src.append({ 'name': name, 'start': start, 'size': len(blob) })
                start += len(blob)
        except OSError:
            os.ftruncate(descriptor, base)
            raise
        return src

    @staticmethod
    def _write_all(descriptor: int, blob: bytes):
        """ Write all the bytes in the file. A system call may write only part of them """
        view = memoryview(blob)
        while view:
            view = view[os.write(descriptor, view):]

    def _month_path(self, when: datetime.datetime) -> str:
        """ Return the events file of the month of when, created with the row of columns if it does
        not exist. Each month has its own file, so no file grows forever, and analyses may load
        only the months they need """
        path = os.path.join(self.folder, f'log-{TsvLog.month(when)}-{self.kind}.tsv')
        if not os.path.exists(path):
            self._create_file(path, '\t'.join(self.columns) + '\n')
        return path

    def _code_path(self, month: str) -> str:
        """ Return the code file of the month, e.g. 202611 """
        return os.path.join(self.folder, f'log-{month}-code.txt')

    @staticmethod
    def _create_file(path: str, text: str):
        """ Create the file with the text (e.g. the header of a month), unless it exists. Several
        processes may create it at the same time, so the text is written in a temporary file (made
        by mkstemp, readable only by its user) and linked to the path, which fails if another
        process linked it first. The file never has two headers or rows before it, nor half a text
        """
        folder = os.path.dirname(path)
        os.makedirs(folder, exist_ok=True)
        descriptor, temporary_path = tempfile.mkstemp(dir=folder, prefix='.log-')
        try:
            with os.fdopen(descriptor, 'w', encoding='utf-8') as file:
                file.write(text)
            os.link(temporary_path, path)
        except FileExistsError:
            pass
        finally:
            os.remove(temporary_path)

    @staticmethod
    def _append_line(path: str, line: str):
        """ Append the line to the file in a single system call. The file is opened in append mode,
        so the lines of several processes do not overwrite or split each other. A row cannot be
        written again without splitting it, so a short write (e.g. a full disk) is only logged """
        data = line.encode('utf-8')
        descriptor = os.open(path, os.O_WRONLY | os.O_APPEND)
        try:
            written = os.write(descriptor, data)
        finally:
            os.close(descriptor)
        if written != len(data):
            logger.error('only %d of %d bytes of a row were written in %s', written, len(data),
                path)

    # Reading --------------------------------------------------------------------------------------

    def read(self):
        """ Yield each event of the log as a dictionary of its cells, month by month, with its data
        parsed. Within a month, rows are in the order they were written, which is not always the
        order of their time cells (e.g. runs are written when they end, with the time they began).
        Rows that do not have the columns of the log are skipped """
        for path in self._month_files():
            with open(path, encoding='utf-8') as file:
                next(file, None)
                for line in file:
                    event = self._parse_row(line.rstrip('\n'))
                    if event:
                        yield event

    def last_event(self) -> dict | None:
        """ Return the last event written in the log, as read() yields it, or None if the log has
        no events. It reads only the end of the last files (MAX_TAIL_BYTES), so it takes the same
        time with a large log, e.g. when a server starts """
        for path in reversed(self._month_files()):
            with open(path, 'rb') as file:
                start = max(0, file.seek(0, os.SEEK_END) - MAX_TAIL_BYTES)
                file.seek(start)
                lines = file.read().decode('utf-8', errors='replace').split('\n')
            # The first line is the columns, or a part of a row before the start, and the last one
            # is empty, or a part of a row that was being written when its server stopped
            for line in reversed(lines[1:-1]):
                event = self._parse_row(line)
                if event:
                    return event
        return None

    def _month_files(self) -> list:
        """ Return the paths of the events files of the log, from the oldest month to the newest """
        pattern = os.path.join(glob.escape(self.folder), f'log-{"[0-9]" * 6}-{self.kind}.tsv')
        return sorted(glob.glob(pattern))

    def _parse_row(self, line: str) -> dict | None:
        """ Return the event of a row of an events file, with its data parsed, or None if the row
        does not have the columns of the log """
        cells = line.split('\t')
        if len(cells) != len(self.columns):
            return None
        event = dict(zip(self.columns, map(TsvLog.parse_cell, cells)))
        event['data'] = TsvLog.parse_data(event.get('data'))
        return event

    def read_code(self, time: str, src) -> dict | None:
        """ Return the files of a solution ({name: code}, in their order) that src, from the data
        of an event (see append_code()), finds in the code file of the month of time, the time cell
        of the event. Return None if src is not valid or points out of the file, the file does not
        exist or is a symbolic link, or a file is not UTF-8. Logs may be edited by hand, so src is
        checked as untrusted data (is_valid_src()), and its files must be inside the code file,
        which bounds what is read. Their sizes are not checked again: the layer that wrote them
        checked them with the limits of its config.py at that time, which may have changed since.
        The caller checks the names (vyg.solution_names_error()) """
        month = TsvLog.month_of_time(time)
        if not month or not TsvLog.is_valid_src(src):
            return None
        try:
            descriptor = os.open(self._code_path(month), os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return None
        try:
            size = os.fstat(descriptor).st_size
            if any(entry['start'] + entry['size'] > size for entry in src):
                return None
            return { entry['name']: TsvLog._read_all(descriptor, entry['start'], entry['size'])
                .decode('utf-8') for entry in src }
        except (OSError, UnicodeDecodeError):
            return None
        finally:
            os.close(descriptor)

    @staticmethod
    def is_valid_src(src) -> bool:
        """ True if src is a non-empty list of objects with different names, and starts and sizes
        that are integers from 0. The sizes are not bounded (see read_code()) """
        if not isinstance(src, list) or not src:
            return False
        if not all(isinstance(entry, dict) and isinstance(entry.get('name'), str)
                and TsvLog._is_count(entry.get('start')) and TsvLog._is_count(entry.get('size'))
                for entry in src):
            return False
        return len({ entry['name'] for entry in src }) == len(src)

    @staticmethod
    def _is_count(value) -> bool:
        """ True if the value is an int (not a bool) from 0 """
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0

    @staticmethod
    def _read_all(descriptor: int, start: int, size: int) -> bytes:
        """ Return the size bytes of the file from the offset start. A system call may read only
        part of them """
        chunks = []
        while size > 0:
            chunk = os.pread(descriptor, size, start)
            if not chunk:
                raise OSError('the code file ended before the code')
            chunks.append(chunk)
            start += len(chunk)
            size -= len(chunk)
        return b''.join(chunks)

    @staticmethod
    def is_code_file(filename: str) -> bool:
        """ True if the name is the one of a code file of a log, e.g. log-202611-code.txt """
        return bool(CODE_FILE_PATTERN.fullmatch(filename))

    # Cells ----------------------------------------------------------------------------------------

    @staticmethod
    def now() -> datetime.datetime:
        """ Return the current moment in UTC, e.g. the arrival of a run, which gives the time cell
        and the month of the files of its events """
        return datetime.datetime.now(datetime.timezone.utc)

    @staticmethod
    def format_time(when: datetime.datetime) -> str:
        """ Return the moment as a time cell: ISO 8601 in UTC with a space and milliseconds, and
        without the time zone, which is always UTC, e.g. 2026-11-29 14:30:00.250. Spreadsheets
        read it as a date and time """
        return (when.astimezone(datetime.timezone.utc).replace(tzinfo=None)
            .isoformat(' ', 'milliseconds'))

    @staticmethod
    def month(when: datetime.datetime) -> str:
        """ Return the month of the moment in UTC, as in the names of the files, e.g. 202611 """
        return when.astimezone(datetime.timezone.utc).strftime('%Y%m')

    @staticmethod
    def month_of_time(time: str) -> str | None:
        """ Return the month of a time cell, as in the names of the files (e.g. 202611 of
        2026-11-29 14:30:00.250), or None if it is not a time cell """
        match = TIME_MONTH_PATTERN.match(time) if isinstance(time, str) else None
        return match[1] + match[2] if match else None

    @staticmethod
    def new_guid() -> str:
        """ Return a random global unique identifier for an event, to join the tables of the logs:
        GUID_BYTES random bytes in hexadecimal """
        return secrets.token_hex(GUID_BYTES)

    @staticmethod
    def format_cell(value, column: str = '') -> str:
        """ Return the value as a TSV cell: tabs, new lines, and other control characters become
        spaces, so each event is one row even if a client sent them, and long texts are truncated,
        except the data column, which is JSON made by format_data() """
        if value is None:
            return ''
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
        text = ''.join(' ' if ord(char) < 32 or ord(char) == 127 else char for char in str(value))
        if column != 'data':
            text = text[:MAX_CELL_LENGTH]
        # A lone dash (e.g. the role of a user without roles) is not a formula
        return "'" + text if text.startswith(FORMULA_STARTS) and text != '-' else text

    @staticmethod
    def parse_cell(cell: str) -> str:
        """ Return the text of a cell written by format_cell(), without the apostrophe that
        protects formulas """
        return cell[1:] if cell.startswith("'") and cell[1:].startswith(FORMULA_STARTS) else cell

    @staticmethod
    def format_data(data: dict):
        """ Return the data of an event as compact JSON, or None if there is no data. JSON escapes
        tabs and new lines, so the data fits in a cell """
        if not data:
            return None
        text = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        if len(text) > MAX_DATA_LENGTH:
            logger.warning('data of an event too long for the log: %d characters', len(text))
            return json.dumps({ 'error': 'data too long' })
        return text

    @staticmethod
    def parse_data(cell: str) -> dict:
        """ Return the JSON object of a data cell, or an empty one if it is empty or not valid """
        try:
            data = json.loads(cell) if cell else {}
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}
