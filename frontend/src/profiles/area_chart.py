""" A chart of stacked areas that grow over the weeks of a section, e.g. the grade of a student and
what each component adds to it (profiles/progress_charts.py). It gives the geometry of the chart,
which templates/chart_macros.html draws in SVG, with the numbers of its weeks. See "Progress of a
student" in design/readme.adoc """
import datetime
import decimal
import typing

from flask_babel import format_decimal

from courses.concept_assessment import grade_text
from courses.section_calendar import WEEK, today
from profiles.week_chart import WeekChart, week_date

# Decimals of the numbers of a week
DECIMALS = 1

class Series(typing.NamedTuple):
    """ An area of the chart """
    name: str
    # The classes of its color, and of the pattern over it, or None (charts.css)
    color: str
    pattern: str | None = None
    # The name of the group of areas of its color, if it has several, one for each pattern
    group: str | None = None

class WeekNumbers(typing.NamedTuple):
    """ The numbers of a week of the chart, as texts """
    # Where the pointer finds it, its left side and its width
    x: float
    width: float
    start: datetime.date
    date: str
    # The value of each area, and their sum
    values: list
    total: str
    # The tooltip
    summary: str

def week_moments(starts: list) -> list:
    """ Return the moments of an area chart of the weeks that start in the given days, whose values
    it shows, as [(position, day)], the position in weeks from the start of the first one: the day
    before the first week, the last day of each week that ended, and now (None), at the end of
    today, or of the last week if it ended, which also has what changed after it. Empty if the
    first week did not come yet """
    if not starts or starts[0] > today():
        return []
    moments = [(0, starts[0] - datetime.timedelta(days=1))]
    for index, start in enumerate(starts):
        days = (today() - start).days + 1
        if days > 0:
            moments.append((index + min(days, 7) / 7, start + WEEK - datetime.timedelta(days=1)))
    return [*moments[:-1], (moments[-1][0], None)]

def number_text(value: float) -> str:
    """ Return a number of a week in the language of the user, e.g. 4.5, rounded as the grades """
    return format_decimal(decimal.Decimal(grade_text(value, DECIMALS)))

class AreaChart(WeekChart):
    """ The chart of some areas over some weeks """

    def __init__(self, starts: list, series: list, points: list, top: float):
        """ A chart of the weeks that start in the given days, of the areas (Series) from the bottom
        to the top, with their values in the moments of week_moments(), as [(position, [value of
        each area])]. The vertical axis goes from 0 to top """
        super().__init__(starts, top)
        self.series = series
        self.points = points

    def is_empty(self) -> bool:
        """ Return whether every area is always 0 """
        return not any(any(values) for _, values in self.points)

    def summary(self, date: str, values: list) -> str:
        """ Return what the week of the given date has, the tooltip of the chart """
        raise NotImplementedError

    def areas(self) -> list:
        """ Return the areas that are not always 0, from the bottom, as [(Series, path)] """
        below = [0.0] * len(self.points)
        areas = []
        for index, series in enumerate(self.series):
            above = [base + values[index] for base, (_, values) in zip(below, self.points)]
            if above != below:
                areas.append((series, self.path(below, above)))
            below = above
        return areas

    def path(self, below: list, above: list) -> str:
        """ Return the path of the area between two lines, given by their value in each point """
        positions = [self.x(position) for position, _ in self.points]
        line = [f'{x},{self.y(value)}' for x, value in zip(positions, above)]
        back = [f'{x},{self.y(value)}' for x, value in zip(positions, below)]
        return f'M{" L".join([*line, *reversed(back)])} Z'

    def weeks(self) -> list:
        """ Return the numbers of the weeks until the current one (WeekNumbers) """
        return [WeekNumbers(self.x(index), round(self.slot, 1), start, week_date(start),
            [number_text(value) for value in values], number_text(sum(values)),
            self.summary(week_date(start), values))
            for index, (start, (_, values)) in enumerate(zip(self.starts, self.points[1:]))]

    def groups(self) -> list:
        """ Return the names of the groups of areas and how many has each one, as [[name, count]],
        or none if the areas have no groups """
        groups = []
        for series in self.series:
            if series.group is None:
                return []
            if groups and groups[-1][0] == series.group:
                groups[-1][1] += 1
            else:
                groups.append([series.group, 1])
        return groups

    def legend(self) -> list:
        """ Return the marks of the legend, as [(color, pattern, name)]: the color of each group, or
        of each area without groups, and then the patterns, without color """
        colors, patterns = {}, {}
        for series in self.series:
            colors.setdefault(series.color, series.group or series.name)
            if series.pattern:
                patterns.setdefault(series.pattern, series.name)
        return [*((color, None, name) for color, name in colors.items()),
            *((None, pattern, name) for pattern, name in patterns.items())]
