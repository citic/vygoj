""" Daily totals of the activity of the users (#226): how many pages each user opened, and how many
solutions they ran, solutions they saved, and questions they answered, each day in each section of
a course, and when they did the last one. The page of a user (profiles/user_activity.py) and the
students of a section show them, since reading them from the activity log (activity_log.py) would
take long in each request. Each event of the log adds one to its row when it is logged
(count_event()), and rebuild() makes the whole table again from the log. See "Activity of the
users" in design/readme.adoc """
import datetime
import typing

from babel.dates import format_timedelta
from flask import current_app as app
from flask_babel import format_date, get_locale, gettext, ngettext
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError

from courses.course_section import CourseSection, Enrollment, section_code
from courses.section_calendar import WEEKDAYS, local_date, today
from db import db, execute_apart
from repos.student_repo import SECTION_CODE_PATTERN
from users import User

# What is counted, in the order of the charts, which are the names of its columns, and the one of
# each event of the activity log. The runs that the limits or the dates rejected are not counted
KINDS = ('visits', 'runs', 'saves', 'answers')
COUNTERS = { 'visit': 'visits', 'run_new': 'runs', 'run_repeated': 'runs', 'run_failed': 'runs',
    'save': 'saves', 'answer': 'answers' }
MAX_COURSE_LENGTH = 64
# Rows that rebuild() stores in each statement
ROWS_PER_INSERT = 1000
# Days since the last activity that are told as days, which tell more than weeks who left a course,
# and not as months or years
MAX_DAYS = 60

class DailyActivity(db.Model):
    """ What a user did in a day in a section of a course """
    __tablename__ = 'daily_activity'
    # Finds the activity of the students of a section
    __table_args__ = (db.Index('daily_activity_section_idx', 'course', 'section_code', 'day'),)
    # Deleting the user deletes their activity
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        primary_key=True)
    # The date in the time zone of the sections (TIME_ZONE)
    day = db.Column(db.Date, primary_key=True)
    # Name of the course and code of the section of the user in it, as in the activity log
    # (NO_SECTION_CODE without enrollment), or both empty for what is not of a course, e.g. the
    # visits to the home page, or of one that the user may not enter
    course = db.Column(db.String(MAX_COURSE_LENGTH), primary_key=True)
    section_code = db.Column(db.String(10), primary_key=True)
    # Whether the user did it in the other section of the course that they take at once, whose work
    # counts in this one too. The totals of the user leave these rows out, to not count it twice
    shared = db.Column(db.Boolean, primary_key=True)
    visits = db.Column(db.Integer, nullable=False)
    runs = db.Column(db.Integer, nullable=False)
    saves = db.Column(db.Integer, nullable=False)
    answers = db.Column(db.Integer, nullable=False)
    # When the user did the last thing that is counted
    last_active = db.Column(db.DateTime(timezone=True), nullable=False)

    @staticmethod
    def of_section(section: CourseSection):
        """ Return the SQL condition of the rows of the section """
        return db.and_(DailyActivity.course == section.course.name,
            DailyActivity.section_code == section_code(section))

    @staticmethod
    def of_user(user_id: int, section: CourseSection | None):
        """ Return the SQL condition of the rows of the user in the section, or in all VygOJ
        without it """
        place = (DailyActivity.of_section(section) if section
            else DailyActivity.shared.is_(False))
        return db.and_(DailyActivity.user_id == user_id, place)

    @staticmethod
    def week():
        """ Return the SQL expression of the first day of the week of the rows, as week_start() """
        weekday = db.cast(db.extract('isodow', DailyActivity.day), db.Integer) - 1
        return DailyActivity.day - (weekday + 7 - WEEKDAYS.index(app.config['FIRST_WEEKDAY'])) % 7

    @staticmethod
    def period(user_id: int, section: CourseSection | None) -> tuple:
        """ Return the first day when the user was active in the section, or in all VygOJ without
        it, and the moment when they were active for the last time, or None and None """
        return tuple(db.session.execute(db.select(db.func.min(DailyActivity.day),
            db.func.max(DailyActivity.last_active))
            .where(DailyActivity.of_user(user_id, section))).one())

    @staticmethod
    def last_active_students(section: CourseSection) -> dict:
        """ Return when each user was active in the section for the last time, as {user id: moment},
        without the ones who never were """
        rows = db.session.execute(db.select(DailyActivity.user_id,
            db.func.max(DailyActivity.last_active)).where(DailyActivity.of_section(section))
            .group_by(DailyActivity.user_id))
        return dict(rows.all())

    @staticmethod
    def weekly_counts(user_id: int, section: CourseSection | None, first: datetime.date) -> dict:
        """ Return what the user did in each week from the day first, the start of one, in the
        section, or in all VygOJ without it, as {first day of the week: {kind: number}}, without
        the weeks when they did nothing """
        rows = (db.select(DailyActivity.week().label('week'),
            *(getattr(DailyActivity, kind) for kind in KINDS))
            .where(DailyActivity.of_user(user_id, section), DailyActivity.day >= first).subquery())
        totals = db.session.execute(db.select(rows.c.week,
            *(db.func.sum(rows.c[kind]) for kind in KINDS)).group_by(rows.c.week))
        return { week: dict(zip(KINDS, counts)) for week, *counts in totals }

    @staticmethod
    def weekly_medians(section: CourseSection, first: datetime.date) -> dict:
        """ Return the median of what the students enrolled in the section did in each week from
        the day first, the start of one, as {first day of the week: median}, also counting the
        ones who did nothing, or an empty dictionary if the section has not two students to
        compare. The weeks when nobody did anything are left out """
        count = CourseSection.student_counts([section]).get(section.id, 0)
        if count < 2:
            return {}
        rows = (db.select(DailyActivity.user_id, DailyActivity.week().label('week'),
            sum(getattr(DailyActivity, kind) for kind in KINDS).label('actions'))
            .join(Enrollment, db.and_(Enrollment.user_id == DailyActivity.user_id,
                Enrollment.section_id == section.id))
            .where(DailyActivity.of_section(section), DailyActivity.day >= first).subquery())
        actions = db.func.sum(rows.c.actions)
        students = (db.select(rows.c.week, actions.label('actions'), db.func.row_number()
            .over(partition_by=rows.c.week, order_by=actions.desc()).label('place'))
            .group_by(rows.c.week, rows.c.user_id).subquery())
        # The one or two students in the middle, from the most active one. The ones who did nothing
        # have no rows, and go at the end
        middle = ((count + 1) // 2, count // 2 + 1)
        medians = {}
        for week, number, place in db.session.execute(db.select(students)
                .where(students.c.place.in_(middle))):
            medians[week] = medians.get(week, 0) + number * middle.count(place) / 2
        return medians

class LastActivity(typing.NamedTuple):
    """ When a user was active for the last time, as the pages show it """
    moment: datetime.datetime
    # How long ago, e.g. 5 days ago, and the date, e.g. Dec 21, 2026
    ago: str
    date: str

    @staticmethod
    def of(moment: datetime.datetime | None) -> 'LastActivity | None':
        """ Return the last activity at the moment, or None if the user never was active """
        if moment is None:
            return None
        day = local_date(moment)
        return LastActivity(moment, days_ago((today() - day).days), format_date(day, 'medium'))

def days_ago(days: int) -> str:
    """ Return how long ago the day some days before today was, e.g. 5 days ago """
    if days <= 0:
        return gettext('today')
    if days == 1:
        return gettext('yesterday')
    if days <= MAX_DAYS:
        return ngettext('%(num)d day ago', '%(num)d days ago', days)
    return format_timedelta(datetime.timedelta(days=-days), granularity='day',
        add_direction=True, locale=get_locale())

# Writing ------------------------------------------------------------------------------------------

def is_section(course, code) -> bool:
    """ True if they may be the name of a course and the code of a section. The rows of a log that
    was edited by hand may have anything """
    return (isinstance(course, str) and 0 < len(course) <= MAX_COURSE_LENGTH
        and isinstance(code, str) and SECTION_CODE_PATTERN.fullmatch(code) is not None)

def counted_places(event: dict) -> list:
    """ Return where an event of the activity log counts, as [(course, section code, shared)]: the
    section of the user, and the other one that they take at once, if their work counts there too.
    The visits to a course have its section only if the user may enter it, so nobody fills the
    table with rows by visiting courses that do not exist """
    course, code = event.get('course'), event.get('section_code')
    if not is_section(course, code):
        return [('', '', False)]
    places = [(course, code, False)]
    other = (event.get('data') or {}).get('shared_section_code')
    if other != code and is_section(course, other):
        places.append((course, other, True))
    return places

def count_event(event: dict, when: datetime.datetime):
    """ Add an event that is being logged, at the moment when, to the activity of its user (see
    activity_log.add_listener()). It has its own transaction, and a failure is logged, but it never
    stops the request: rebuild() counts the event later """
    counter = COUNTERS.get(event['event'])
    if not counter or not event.get('user'):
        return
    try:
        for place in counted_places(event):
            execute_apart(increment(event['user'], place, counter, when))
    except SQLAlchemyError:
        app.logger.exception('could not count a %s event in the activity of its user',
            event['event'])

def increment(username: str, place: tuple, counter: str, when: datetime.datetime):
    """ Return the statement that adds one to the counter of the user in the place (see
    counted_places()) in the day of when. It does nothing if the user was deleted meanwhile """
    course, code, shared = place
    values = { 'day': local_date(when), 'course': course, 'section_code': code, 'shared': shared,
        **{ kind: int(kind == counter) for kind in KINDS }, 'last_active': when }
    columns = DailyActivity.__table__.columns
    statement = postgresql.insert(DailyActivity).from_select(['user_id', *values],
        db.select(User.id, *(db.literal(value, columns[name].type)
            for name, value in values.items())).where(User.username == username))
    # The runs are logged when they end, with the time when they arrived
    return statement.on_conflict_do_update(constraint=DailyActivity.__table__.primary_key, set_={
        counter: columns[counter] + 1,
        'last_active': db.func.greatest(columns['last_active'], statement.excluded.last_active) })

# Rebuilding ---------------------------------------------------------------------------------------

def rebuild(events) -> int:
    """ Replace the activity of every user with the one of the events of the log
    (activity_log.read_events()), and return the number of rows. The deleted users are left out,
    also the ones whose username was given to another user later """
    totals = {}
    for event in events:
        if event['event'] == 'user_delete':
            totals.pop(event['data'].get('username'), None)
        elif event['event'] in COUNTERS and event['user']:
            add_event(totals.setdefault(event['user'], {}), event)
    user_ids = dict(db.session.execute(db.select(User.username, User.id)).all())
    rows = [{ 'user_id': user_ids[username],
        **dict(zip(('day', 'course', 'section_code', 'shared'), key)), **values }
        for username, user_rows in totals.items() if username in user_ids
        for key, values in user_rows.items()]
    # The events that the servers count from here wait until the end, to go on from the new rows
    db.session.execute(db.text('LOCK TABLE daily_activity IN SHARE ROW EXCLUSIVE MODE'))
    db.session.execute(db.delete(DailyActivity))
    for start in range(0, len(rows), ROWS_PER_INSERT):
        db.session.execute(db.insert(DailyActivity), rows[start:start + ROWS_PER_INSERT])
    db.session.commit()
    return len(rows)

def event_moment(event: dict) -> datetime.datetime | None:
    """ Return the moment of an event of the log, or None if it has no valid time, e.g. in a log
    that was edited by hand """
    try:
        moment = datetime.datetime.fromisoformat(event['time']).replace(
            tzinfo=datetime.timezone.utc)
        # A moment at the ends of the calendar has no date in the time zone of the sections
        local_date(moment)
    except (TypeError, ValueError, OverflowError):
        return None
    return moment

def add_event(user_rows: dict, event: dict):
    """ Add an event of the log to the rows of its user, {(day, course, section code, shared):
    values}, unless it has no valid time """
    when = event_moment(event)
    if when is None:
        return
    for place in counted_places(event):
        values = user_rows.setdefault((local_date(when), *place), { **dict.fromkeys(KINDS, 0),
            'last_active': when })
        values[COUNTERS[event['event']]] += 1
        values['last_active'] = max(values['last_active'], when)
