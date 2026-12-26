""" The activity of a user in their page (#226), which who opens it sees as
profiles/user_access.py allows: when they were active for the last time, and a chart per week of
what they did (profiles/activity_chart.py), from the daily totals of daily_activity.py. The user
and the administrators see the one of all VygOJ and the ones of their last sections, and a
professor only the ones of the sections where the user is a student of theirs, beside the median
of the section. See "Activity of the users" in design/readme.adoc """
import datetime
import typing

from courses.course_section import CourseSection
from courses.section_calendar import WEEK, today, week_start
from daily_activity import KINDS, DailyActivity, LastActivity
from profiles.activity_chart import ActivityChart, Week
from profiles.user_access import UserAccess
from users import is_admin

# Weeks of a chart, at most, the last ones, and at least if the section does not tell its dates
MAX_WEEKS, MIN_WEEKS = 53, 12
# Charts of sections in a page, the ones of the last ones
MAX_SECTIONS = 4

class UserActivity(typing.NamedTuple):
    """ The activity of a user in a section, or in all VygOJ """
    # The section, as record_view(), or None
    record: dict | None
    last: LastActivity | None
    chart: ActivityChart

    def is_empty(self) -> bool:
        """ True if the chart has nothing to show """
        return not self.chart.has_medians() and not any(week.total() for week in self.chart.weeks)

def activities(access: UserAccess, records: list) -> list:
    """ Return the activity of the user of the page that the logged user may see (UserActivity),
    given the sections that they see of the user, the newest first, as [(section, record_view())]
    """
    # The median tells what the other students do, so it is not for the students
    shows_median = not access.is_own or is_admin()
    started = [(section, record) for section, record in records if section.has_started()]
    shown = [user_activity(access.user.id, section, record, shows_median)
        for section, record in started[:MAX_SECTIONS]]
    if access.sees_everything():
        shown.insert(0, user_activity(access.user.id))
    return shown

def user_activity(user_id: int, section: CourseSection = None, record: dict = None,
        shows_median: bool = False) -> UserActivity:
    """ Return the activity of the user in the section, with the median of its students if it is
    shown, or in all VygOJ without section """
    first_day, last_active = DailyActivity.period(user_id, section)
    starts = shown_weeks(section, first_day)
    counts = DailyActivity.weekly_counts(user_id, section, starts[0])
    medians = DailyActivity.weekly_medians(section, starts[0]) if section and shows_median else {}
    current = week_start(today())
    weeks = [Week(start, counts.get(start, dict.fromkeys(KINDS, 0)),
        # The weeks when nobody did anything have no median, which is 0
        medians.get(start, 0) if medians and start <= current else None, start > current)
        for start in starts]
    return UserActivity(record, LastActivity.of(last_active), ActivityChart(weeks))

def shown_weeks(section: CourseSection | None, first_day: datetime.date | None) -> list:
    """ Return the first days of the weeks of a chart, at most the last MAX_WEEKS: all the weeks of
    the section, also the ones that did not come yet, so the chart tells how much of it remains,
    or, without a section or its dates, the last ones since the first day when the user was
    active, MIN_WEEKS at least """
    last = week_start(section.end_date if section and section.end_date else today())
    if section and section.start_date:
        first = week_start(section.start_date)
    else:
        first = min(week_start(first_day or today()), last - (MIN_WEEKS - 1) * WEEK)
    first = max(min(first, last), last - (MAX_WEEKS - 1) * WEEK)
    return [first + index * WEEK for index in range((last - first).days // 7 + 1)]
