""" The chart of the activity of a user per week (profiles/user_activity.py): a column for each week
with what they did, by kinds, one above the other, and a line with the median of the students of
the section. It gives the geometry of the chart, which templates/activity_macros.html draws in
SVG, with the texts and the numbers of its weeks. See "Activity of the users" in
design/readme.adoc """
import datetime
import typing

from flask_babel import format_decimal, gettext, lazy_gettext

from daily_activity import KINDS
from profiles.week_chart import LEFT, WeekChart, tick_step, week_date

# Names of what is counted, in the order of the columns, from the bottom, and of the legend
KIND_NAMES = {
    'visits': lazy_gettext('Visits'),
    'runs': lazy_gettext('Runs'),
    'saves': lazy_gettext('Saves'),
    'answers': lazy_gettext('Answers'),
}
# Largest width of a column, part of the space of its week that it takes, gap between its parts, and
# radius of its top corners
COLUMN_WIDTH, COLUMN_RATIO, GAP, RADIUS = 24, 0.7, 2, 4

class Week(typing.NamedTuple):
    """ What a user did in a week """
    start: datetime.date
    # {kind: number}, with every kind of KINDS
    counts: dict
    # The median of the section, or None if it is not shown or the week did not come yet
    median: float | None = None
    # Whether the week did not come yet
    future: bool = False

    def total(self) -> int:
        """ Return how many things the user did """
        return sum(self.counts.values())

    def date(self) -> str:
        """ Return the first day of the week in the language of the user, e.g. Aug 3 """
        return week_date(self.start)

    def median_text(self) -> str:
        """ Return the median in the language of the user, e.g. 12.5, or an empty text """
        return '' if self.median is None else format_decimal(self.median)

    def summary(self) -> str:
        """ Return what the week has, the tooltip of its column """
        counts = ', '.join(f'{name}: {self.counts[kind]}' for kind, name in KIND_NAMES.items())
        text = gettext('Week of %(date)s', date=self.date()) + f'. {counts}'
        if self.median is None:
            return text
        return text + '. ' + gettext('Median of the section: %(median)s',
            median=self.median_text())

class ActivityChart(WeekChart):
    """ The chart of some weeks, in their order """

    def __init__(self, weeks: list):
        """ A chart of the given weeks (Week) """
        top = max((max(week.total(), week.median or 0) for week in weeks), default=0)
        self.step = tick_step(top)
        # The axis ends in the first line that is not below the highest value
        super().__init__([week.start for week in weeks],
            max(-(-top // self.step), 1) * self.step)
        self.weeks = weeks

    @staticmethod
    def names() -> dict:
        """ Return the names of what is counted, for the legend and the table """
        return KIND_NAMES

    def has_medians(self) -> bool:
        """ True if the chart has the line of the median """
        return any(week.median is not None for week in self.weeks)

    def values(self) -> list:
        """ Return the values of the lines of the vertical axis, from 0 """
        return list(range(0, int(self.top) + 1, self.step))

    def columns(self) -> list:
        """ Return the columns of the weeks, as [(x, width, week, parts)], with the area where the
        pointer finds each one, which is wider than its parts, [(kind, path)] """
        return [(round(LEFT + index * self.slot, 1), round(self.slot, 1), week,
            self.parts(index, week)) for index, week in enumerate(self.weeks)]

    def parts(self, index: int, week: Week) -> list:
        """ Return the parts of the column of the week, as [(kind, path)], from the bottom. The
        parts are separated, and the last one has round corners """
        width = min(COLUMN_WIDTH, self.slot * COLUMN_RATIO)
        x = LEFT + (index + 0.5) * self.slot - width / 2
        kinds = [kind for kind in KINDS if week.counts[kind]]
        parts, below = [], 0
        for kind in kinds:
            bottom, top = self.y(below), self.y(below + week.counts[kind])
            if parts:
                # A part lower than the gap keeps half of its height, so it does not disappear
                bottom -= min(GAP, (bottom - top) / 2)
            radius = min(RADIUS, width / 2, bottom - top) if kind == kinds[-1] else 0
            parts.append((kind, column_path(x, top, width, bottom - top, radius)))
            below += week.counts[kind]
        return parts

    def median_path(self) -> str:
        """ Return the path of the line of the medians, with a step for each week """
        points = [(index, self.y(week.median)) for index, week in enumerate(self.weeks)
            if week.median is not None]
        steps = [f'{LEFT + index * self.slot:.1f},{y} H{LEFT + (index + 1) * self.slot:.1f}'
            for index, y in points]
        # The weeks with a median go together, from the first one until the current one
        return 'M' + ' L'.join(steps) if steps else ''

def column_path(x: float, y: float, width: float, height: float, radius: float) -> str:
    """ Return the path of a rectangle whose top corners have the radius """
    corner = f'{radius:.1f}'
    return (f'M{x:.1f},{y + height:.1f} V{y + radius:.1f} q0,-{corner} {corner},-{corner} '
        f'H{x + width - radius:.1f} q{corner},0 {corner},{corner} V{y + height:.1f} Z')
