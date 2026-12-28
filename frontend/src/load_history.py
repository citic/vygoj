""" History of the load of each backend, from its samples (backend_samples.py), for the page where
the administrators monitor them (backend_monitor.py): a chart per backend with a column for each
step of the last hour, day, week, or month. It gives the geometry of the charts, which
templates/monitor_state.html draws in SVG. See "Monitor of the backends" in design/readme.adoc """
import datetime
import typing

from babel.dates import format_skeleton, format_time
from flask_babel import get_locale, gettext, lazy_gettext, ngettext

from backend_samples import BackendSample
from courses.section_calendar import time_zone
from db import db, read_connection

# Size of a chart, in the units of its SVG, which the page scales to its width, and of the margins
# of its columns, with the numbers of the axis on the left and the times below
WIDTH, HEIGHT = 640, 134
LEFT, RIGHT, TOP, BOTTOM = 46, 8, 8, 26
# Percentages of the lines of the vertical axis
TICKS = (0, 50, 100)
# Room of the text of a time at each side of its position, so it does not leave the chart
TIME_MARGIN = 20

class Period(typing.NamedTuple):
    """ A period that the charts show, until now """
    name: str
    # Time of each column, and how many columns
    step: datetime.timedelta
    count: int
    # Return a value that changes with the local time where a column has its time below it
    mark: typing.Callable
    # True if the times below are dates
    dates: bool = False

# The periods by their name in the URL, the first one by default. The month is the one that the
# samples are kept (SAMPLES_KEPT)
PERIODS = {
    'hour': Period(lazy_gettext('Last hour'), datetime.timedelta(minutes=1), 60,
        lambda time: time.minute // 10),
    'day': Period(lazy_gettext('Last day'), datetime.timedelta(minutes=15), 96,
        lambda time: time.hour // 3),
    'week': Period(lazy_gettext('Last week'), datetime.timedelta(hours=1), 168,
        lambda time: time.toordinal(), dates=True),
    'month': Period(lazy_gettext('Last month'), datetime.timedelta(hours=6), 120,
        lambda time: time.toordinal() // 5, dates=True),
}
DEFAULT_PERIOD = 'hour'

class Column(typing.NamedTuple):
    """ The samples of a backend in a step of the period """
    # When the step starts, in the time zone of the sections
    start: datetime.datetime
    # Average and highest load of the samples that it answered, percentages, or None without them
    load: float | None
    peak: float | None
    # Samples that it did not answer
    missed: int

class LoadHistory:
    """ The load of every backend in a period until now """

    def __init__(self, period: Period):
        """ Read the samples of the period """
        self.period = period
        now = datetime.datetime.now(datetime.timezone.utc)
        # Steps are counted from 1970, so a column keeps its samples while the time goes on
        self.step = int(period.step.total_seconds())
        self.last = int(now.timestamp()) // self.step
        rows = self.read(now)
        self.charts = [LoadChart(uri, period, [self.column(rows, uri, step)
            for step in range(self.last - period.count + 1, self.last + 1)])
            for uri in BackendSample.uris()]

    def read(self, now: datetime.datetime) -> dict:
        """ Return the average and highest load, and the samples without answer, of each backend in
        each step with samples, as {(uri, step): (load, peak, missed)} """
        step = db.cast(db.func.floor(db.extract('epoch', BackendSample.taken) / self.step),
            db.BigInteger)
        load = BackendSample.load()
        first = datetime.datetime.fromtimestamp((self.last - self.period.count) * self.step,
            datetime.timezone.utc)
        with read_connection() as connection:
            rows = connection.execute(db.select(BackendSample.uri, step,
                db.func.avg(load).filter(BackendSample.online),
                db.func.max(load).filter(BackendSample.online),
                db.func.count().filter(db.not_(BackendSample.online)))
                .where(BackendSample.uri.in_(BackendSample.uris()), BackendSample.taken >= first,
                    BackendSample.taken <= now)
                .group_by(BackendSample.uri, step)).all()
        return { (uri, number): tuple(values) for uri, number, *values in rows }

    def column(self, rows: dict, uri: str, step: int) -> Column:
        """ Return the column of the backend in the step. Two samples may be a bit more than a
        minute apart, so a minute without samples has the load of the minute before """
        values = rows.get((uri, step))
        if values is None and self.step <= 60 and (uri, step - 1) in rows:
            values = (*rows[uri, step - 1][:2], 0)
        start = datetime.datetime.fromtimestamp(step * self.step, datetime.timezone.utc)
        return Column(start.astimezone(time_zone()), *(values or (None, None, 0)))

    def steps(self) -> list:
        """ Return the numbers of the charts for a table, the newest step first, as [(time, [load
        of each backend, or None])], without the steps where no backend has samples """
        rows = zip(*(chart.columns for chart in self.charts))
        return [(self.charts[0].time_text(columns[0]), [column.load for column in columns])
            for columns in reversed(list(rows))
            if any(column.load is not None or column.missed for column in columns)]

class LoadChart:
    """ The chart of the load of a backend """

    def __init__(self, uri: str, period: Period, columns: list):
        """ The chart of the columns (Column) of the backend at the URI, from the oldest one """
        self.uri = uri
        self.period = period
        self.columns = columns
        self.slot = (WIDTH - LEFT - RIGHT) / len(columns)

    @staticmethod
    def area() -> dict:
        """ Return the size of the chart, and the limits of its columns """
        return { 'width': WIDTH, 'height': HEIGHT, 'left': LEFT, 'right': WIDTH - RIGHT,
            'top': TOP, 'bottom': HEIGHT - BOTTOM }

    def x(self, index: int) -> float:
        """ Return the horizontal position of the start of a column """
        return round(LEFT + index * self.slot, 1)

    @staticmethod
    def y(load: float) -> float:
        """ Return the vertical position of a load """
        return round(HEIGHT - BOTTOM - min(load, 100) / 100 * (HEIGHT - TOP - BOTTOM), 1)

    @staticmethod
    def ticks() -> list:
        """ Return the lines of the vertical axis, as [(position, text)] """
        return [(LoadChart.y(value), f'{value}%') for value in TICKS]

    def dates(self) -> list:
        """ Return the times below the columns, as [(position, text)], where they change """
        texts = []
        before = (self.columns[0].start - self.period.step).astimezone(time_zone())
        for index, column in enumerate(self.columns):
            x = self.x(index)
            if (self.period.mark(column.start) != self.period.mark(before)
                    and LEFT + TIME_MARGIN <= x <= WIDTH - TIME_MARGIN):
                texts.append((x, self.mark_text(column.start)))
            before = column.start
        return texts

    def mark_text(self, start: datetime.datetime) -> str:
        """ Return the text of a time below the chart, e.g. 3:00 PM, or Dec 22 """
        if self.period.dates:
            return format_skeleton('MMMd', start.date(), locale=get_locale())
        return format_time(start, 'short', tzinfo=start.tzinfo, locale=get_locale())

    def time_text(self, column: Column) -> str:
        """ Return when a column starts, with its date if the period has several days """
        time = format_time(column.start, 'short', tzinfo=column.start.tzinfo, locale=get_locale())
        if self.period.step * self.period.count <= datetime.timedelta(hours=1):
            return time
        return f'{format_skeleton("MMMd", column.start.date(), locale=get_locale())}, {time}'

    def path(self) -> str:
        """ Return the path of the columns: a shape for each run of columns with load, without
        lines between them """
        parts = []
        bottom = self.y(0)
        is_open = False
        for index, column in enumerate(self.columns):
            if column.load is None:
                parts += [f'V{bottom}Z'] if is_open else []
                is_open = False
                continue
            parts.append(f'{"" if is_open else f"M{self.x(index)},{bottom}"}V{self.y(column.load)}'
                f'H{self.x(index + 1)}')
            is_open = True
        return ''.join(parts) + (f'V{bottom}Z' if is_open else '')

    def missed(self) -> list:
        """ Return the horizontal positions of the columns with samples that the backend did not
        answer """
        return [self.x(index) for index, column in enumerate(self.columns) if column.missed]

    def slots(self) -> list:
        """ Return the room of each column with samples and its tooltip, as [(position, text)] """
        return [(self.x(index), '. '.join(filter(None,
            (self.time_text(column), *column_texts(column)))))
            for index, column in enumerate(self.columns)
            if column.load is not None or column.missed]

    def summary(self) -> tuple:
        """ Return the texts of the load of the whole period and of its samples without answer
        (column_texts()), for below the chart and for who cannot see it """
        loads = [column.load for column in self.columns if column.load is not None]
        peaks = [column.peak for column in self.columns if column.peak is not None]
        return column_texts(Column(self.columns[0].start,
            sum(loads) / len(loads) if loads else None, max(peaks, default=None),
            sum(column.missed for column in self.columns)))

def column_texts(column: Column) -> tuple:
    """ Return the load of a column, or of a whole chart, and how many samples the backend did not
    answer, as two texts. The second one is empty if it answered all of them, and the first one if
    it answered none """
    load = missed = ''
    if column.load is not None:
        load = gettext('Average load: %(load)s, highest: %(peak)s',
            load=f'{round(column.load)}%', peak=f'{round(column.peak)}%')
    if column.missed:
        missed = ngettext('%(num)d sample without answer', '%(num)d samples without answer',
            column.missed)
    return load if load or missed else gettext('No samples'), missed
