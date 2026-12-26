""" What the charts per week of a user share (profiles/activity_chart.py, profiles/area_chart.py):
the weeks that they show, the size of their SVG, and the geometry of their axes, with the dates of
the weeks below. templates/chart_macros.html draws them. See "Activity of the users" in
design/readme.adoc """
import datetime

from babel.dates import format_skeleton
from flask_babel import get_locale

from courses.course_section import CourseSection
from courses.section_calendar import WEEK, today, week_start

# Weeks of a chart, at most, the last ones, and at least if the section does not tell its dates
MAX_WEEKS, MIN_WEEKS = 53, 12
# Size of the chart, in the units of its SVG, which the page scales to its width, and of the
# margins of the weeks, with the numbers of the axis on the left and the dates below
WIDTH, HEIGHT = 640, 200
LEFT, RIGHT, TOP, BOTTOM = 40, 8, 10, 26
# Most lines of the vertical axis above 0, and dates of the horizontal one
MAX_TICKS, MAX_DATES = 4, 8

def shown_weeks(section: CourseSection | None, first_day: datetime.date | None) -> list:
    """ Return the first days of the weeks of a chart, at most the last MAX_WEEKS: all the weeks of
    the section, also the ones that did not come yet, so the chart tells how much of it remains,
    or, without a section or its dates, the last ones since the first day when the user did
    something, MIN_WEEKS at least """
    last = week_start(section.end_date if section and section.end_date else today())
    if section and section.start_date:
        first = week_start(section.start_date)
    else:
        first = min(week_start(first_day or today()), last - (MIN_WEEKS - 1) * WEEK)
    first = max(min(first, last), last - (MAX_WEEKS - 1) * WEEK)
    return [first + index * WEEK for index in range((last - first).days // 7 + 1)]

def week_date(start: datetime.date) -> str:
    """ Return the first day of a week in the language of the user, e.g. Aug 3 """
    return format_skeleton('MMMd', start, locale=get_locale())

def tick_step(top: float, max_ticks: int = MAX_TICKS) -> int:
    """ Return the distance between the lines of an axis from 0 to top, a round number (1, 2, 5, 10,
    20...) that gives it at most max_ticks lines above 0 """
    power = 1
    while True:
        for digit in (1, 2, 5):
            if top <= digit * power * max_ticks:
                return digit * power
        power *= 10

class WeekChart:
    """ The axes of a chart of some weeks """

    def __init__(self, starts: list, top: float):
        """ A chart of the weeks that start in the given days, in their order, whose vertical axis
        goes from 0 to top """
        self.starts = starts
        self.top = top
        self.slot = (WIDTH - LEFT - RIGHT) / max(len(starts), 1)

    @staticmethod
    def area() -> dict:
        """ Return the width and height of the chart, and the limits of its weeks """
        return { 'width': WIDTH, 'height': HEIGHT, 'left': LEFT, 'right': WIDTH - RIGHT,
            'bottom': HEIGHT - BOTTOM }

    def x(self, position: float) -> float:
        """ Return the horizontal position of a moment, in weeks from the start of the first one """
        return round(LEFT + position * self.slot, 1)

    def y(self, value: float) -> float:
        """ Return the vertical position of a value """
        return round(HEIGHT - BOTTOM - value / self.top * (HEIGHT - TOP - BOTTOM), 1)

    def values(self) -> list:
        """ Return the values of the lines of the vertical axis, from 0 """
        raise NotImplementedError

    def ticks(self) -> list:
        """ Return the lines of the vertical axis, as [(position, value)], from 0 """
        return [(self.y(value), value) for value in self.values()]

    def dates(self) -> list:
        """ Return the dates below the weeks, as [(position, text)]: of all the weeks, or of one of
        every few, if they do not fit """
        every = -(-len(self.starts) // MAX_DATES) or 1
        return [(self.x(index + 0.5), week_date(start))
            for index, start in enumerate(self.starts) if index % every == 0]
