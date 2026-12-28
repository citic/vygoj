""" History of the load of each backend, from its samples (backend_samples.py), for the page where
the administrators monitor them (backend_monitor.py): the load of each minute of a day, for today
and for the days before that VygOJ keeps. static/js/admin/day-charts.js draws a chart per day, with
a column of pixels per minute. See "Monitor of the backends" in design/readme.adoc """
import datetime
import time

from babel.dates import format_skeleton
from flask_babel import get_locale, gettext, ngettext

from backend_samples import SAMPLES_KEPT, BackendSample
from courses.section_calendar import in_time_zone, time_zone, today
from db import db, read_connection

# Minutes of a day, the width of its chart in pixels
MINUTES = 24 * 60
# Days before today that the page shows: with today, the ones that the samples are kept
PAST_DAYS = SAMPLES_KEPT.days - 1

class DayLoad:
    """ The load of a backend in a day, in the time zone of the sections """

    def __init__(self, date: datetime.date):
        """ A day without samples """
        self.date = date
        # Average load of the samples of each minute, a percentage, or None without them
        self.values = [None] * MINUTES
        # The highest load of a sample
        self.peak = None
        # Minutes with samples that the backend did not answer
        self.missed = []

    def add(self, minute: int, load: float | None, peak: float | None, missed: int):
        """ Add the samples of a minute: their average and highest load, or None if the backend
        answered none, and how many it did not answer """
        if load is not None:
            self.values[minute] = load
            self.peak = max(self.peak or 0, peak)
        if missed:
            self.missed.append(minute)

    def is_empty(self) -> bool:
        """ True if the day has no samples """
        return self.peak is None and not self.missed

    def average(self) -> float | None:
        """ Return the average load of the day, or None if the backend never answered """
        loads = [load for load in self.values if load is not None]
        return sum(loads) / len(loads) if loads else None

    def name(self) -> str:
        """ Return the date in the language of the page, with its weekday, e.g. Sun, Dec 27 """
        return format_skeleton('MMMEd', self.date, locale=get_locale())

    def values_text(self) -> str:
        """ Return the load of the minutes until the last one with samples, separated by commas,
        with nothing in the ones without them, e.g. 12,15,,20 """
        return ','.join('' if load is None else str(percentage(load))
            for load in self.values).rstrip(',')

    def missed_text(self) -> str:
        """ Return the minutes with samples without answer, separated by commas """
        return ','.join(map(str, self.missed))

    def summary(self) -> str:
        """ Return the day as text, for who cannot see its chart """
        texts = [self.name()]
        if self.peak is not None:
            texts.append(gettext('Average load: %(load)s, highest: %(peak)s',
                load=f'{percentage(self.average())}%', peak=f'{percentage(self.peak)}%'))
        if self.missed:
            texts.append(ngettext('%(num)d minute without answer',
                '%(num)d minutes without answer', len(self.missed)))
        if self.is_empty():
            texts.append(gettext('No samples'))
        return '. '.join(texts)

def percentage(load: float) -> int:
    """ Return the load as an integer percentage """
    return min(round(load), 100)

def read_minutes(uris: list, first: datetime.date, last: datetime.date) -> dict:
    """ Return the average and highest load, and the samples without answer, of the given backends
    in each minute with samples from the first day to the last one, as {(uri, minute since 1970):
    (load, peak, missed)} """
    start, end = (in_time_zone(datetime.datetime.combine(day, datetime.time()))
        for day in (first, last + datetime.timedelta(days=1)))
    minute = db.cast(db.func.floor(db.extract('epoch', BackendSample.taken) / 60), db.BigInteger)
    load = BackendSample.load()
    with read_connection() as connection:
        rows = connection.execute(db.select(BackendSample.uri, minute,
            db.func.avg(load).filter(BackendSample.online),
            db.func.max(load).filter(BackendSample.online),
            db.func.count().filter(db.not_(BackendSample.online)))
            .where(BackendSample.uri.in_(uris), BackendSample.taken >= start,
                BackendSample.taken < end)
            .group_by(BackendSample.uri, minute)).all()
    return { (uri, number): tuple(values) for uri, number, *values in rows }

def day_loads(uris: list, first: datetime.date, last: datetime.date) -> dict:
    """ Return the load of the given backends from the first day to the last one, as {uri: [DayLoad,
    the newest first]}. A minute has the place of its local time, so in the day when the clocks
    are set back, the second time of the repeated hour takes the place of the first one """
    count = (last - first).days + 1
    days = { uri: { day.date: day for day in (DayLoad(last - datetime.timedelta(days=index))
        for index in range(count)) } for uri in uris }
    minutes = read_minutes(uris, first, last)
    now = int(time.time()) // 60
    # Two samples may be a bit more than a minute apart, so a minute without samples is as the
    # minute before
    for (uri, minute), values in list(minutes.items()):
        if minute < now:
            minutes.setdefault((uri, minute + 1), values)
    for (uri, minute), values in sorted(minutes.items()):
        moment = datetime.datetime.fromtimestamp(minute * 60, time_zone())
        # The minute after the last one of the last day is of another day
        if moment.date() in days[uri]:
            days[uri][moment.date()].add(moment.hour * 60 + moment.minute, *values)
    return { uri: list(loads.values()) for uri, loads in days.items() }

def today_loads() -> dict:
    """ Return the load of each backend today, as {uri: DayLoad}, in the order of BACKENDS """
    day = today()
    return { uri: days[0] for uri, days in day_loads(BackendSample.uris(), day, day).items() }

def past_loads(uri: str) -> list:
    """ Return the load of a backend in the PAST_DAYS days before today (DayLoad), the newest
    first, without the ones before its first sample """
    last = today() - datetime.timedelta(days=1)
    days = day_loads([uri], last - datetime.timedelta(days=PAST_DAYS - 1), last)[uri]
    while days and days[-1].is_empty():
        days.pop()
    return days
