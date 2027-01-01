""" The schedule of a section: its lessons of each week, which people write as a text, e.g.
"Mon 9:00-12:00, Thu 10:00-12:00", in any language of the interface, or with the letters of the
days that Costa Rican universities use, e.g. "K-V 17-18:50", Tuesday and Friday. The database keeps
each lesson, so they can be compared, and each user reads them in their language. See "Sections of
an offer" in design/readme.adoc """
import datetime
import re

from babel.dates import get_day_names
from flask_babel import get_locale
from sqlalchemy.orm import declared_attr

from data_table import fold
from db import db
from users import LANGUAGES

# Longest text of a schedule, and most lessons of a section in a week
MAX_SCHEDULE_LENGTH = 200
MAX_LESSONS = 14
# The letters of the days, from Monday: K is Tuesday (martes), and M Wednesday (miércoles)
DAY_LETTERS = 'lkmjvsd'
# Fewest letters that tell a day by its name, e.g. ma for martes
MIN_DAY_LENGTH = 2
# The words between the days, which the hyphen, the comma, and the slash separate too
AND_WORDS = ('and', 'y', 'e')
TIME = r'([01]?\d|2[0-3])(?::([0-5]\d))?(?!\d)'
# One or several days with the times of their lesson, in lowercase and without accents
DAYS_AND_TIMES = re.compile(rf'([^\d]+){TIME}\s*(?:[-–—]|a|to)\s*{TIME}')

class ScheduleError(ValueError):
    """ The text is not a schedule """

class WeekHours:
    """ Some hours of a day of each week, which parse_schedule() reads """
    # The day of the week, from 1, Monday, to 7, Sunday, as date.isoweekday()
    day = db.Column(db.Integer, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)

    def times(self) -> tuple:
        """ Return the day, start, and end of the hours, as parse_schedule() """
        return self.day, self.start_time, self.end_time

class SectionLesson(WeekHours, db.Model):
    """ A lesson of a section each week """
    __tablename__ = 'section_lessons'
    __table_args__ = (
        db.CheckConstraint('day BETWEEN 1 AND 7', name='section_lessons_day_check'),
        db.CheckConstraint('start_time < end_time', name='section_lessons_time_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # Deleting the section deletes its lessons
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        nullable=False, index=True)

class WithLessons:
    """ The lessons of a section (OfferedInTerm) """

    @declared_attr
    def lessons(self):
        """ The rows of SectionLesson of the section, in the order of the week """
        return db.relationship(SectionLesson, cascade='all, delete-orphan', passive_deletes=True,
            order_by=(SectionLesson.day, SectionLesson.start_time))

    @property
    def lesson_times(self) -> list:
        """ The lessons of the section, as [(day, start, end)] """
        return [lesson.times() for lesson in self.lessons]

    @lesson_times.setter
    def lesson_times(self, times: list):
        """ Change the lessons of the section, keeping the rows of the ones that it had """
        lessons = { lesson.times(): lesson for lesson in self.lessons }
        self.lessons = [lessons.get((day, start, end)) or SectionLesson(day=day, start_time=start,
            end_time=end) for day, start, end in times]

    def lesson_texts(self) -> list:
        """ Return the text of each lesson of the section in the language of the user """
        return write_lessons(self.lesson_times)

    def schedule(self) -> str:
        """ Return the schedule of the section in the language of the user """
        return write_schedule(self.lesson_times)

def find_day(word: str) -> int | None:
    """ Return the day of the first letters of its name in any language of the interface, or None if
    they are not of a day, or are of several """
    days = { day + 1 for language in LANGUAGES
        for day, name in get_day_names('wide', locale=language).items()
        if fold(name).startswith(word) }
    return days.pop() if len(word) >= MIN_DAY_LENGTH and len(days) == 1 else None

def parse_days(text: str) -> list:
    """ Return the days of the text, e.g. [2, 5] for "k-v", "kv", or "mar y vie". Raise
    ScheduleError if a word is not a day, or if there are none """
    days = []
    for word in re.findall(r'[^\W\d_]+', text):
        day = find_day(word)
        if day is not None:
            days.append(day)
        elif set(word) <= set(DAY_LETTERS):
            days.extend(DAY_LETTERS.index(letter) + 1 for letter in word)
        elif word not in AND_WORDS:
            raise ScheduleError(text)
    if not days:
        raise ScheduleError(text)
    return days

def parse_schedule(text: str) -> list:
    """ Return the lessons of the text in the order of the week, as [(day, start, end)], none for an
    empty one. Raise ScheduleError if it is not a schedule, if a lesson ends before it starts, or if
    two of them are at once """
    text = fold(text).strip(' ,;./')
    lessons, position = [], 0
    while position < len(text):
        match = DAYS_AND_TIMES.match(text, position)
        if not match:
            raise ScheduleError(text)
        start, end = (datetime.time(int(hour), int(minute or 0))
            for hour, minute in (match.group(2, 3), match.group(4, 5)))
        lessons += [(day, start, end) for day in parse_days(match[1])]
        position = match.end()
    lessons.sort()
    if len(lessons) > MAX_LESSONS or any(start >= end for _, start, end in lessons) or any(
            day == next_day and end > next_start
            for (day, _, end), (next_day, next_start, _) in zip(lessons, lessons[1:])):
        raise ScheduleError(text)
    return lessons

def day_names() -> list:
    """ Return the names of the days of the week, from Monday, in the language of the user, with a
    capital letter, e.g. Lunes """
    names = get_day_names('wide', locale=get_locale())
    return [names[day].capitalize() for day in range(7)]

def short_time(time: datetime.time) -> str:
    """ Return the time as the schedules write it, e.g. 9:00 """
    return f'{time.hour}:{time.minute:02d}'

def write_lessons(lessons: list) -> list:
    """ Return the texts of the lessons, [(day, start, end)], in the language of the user, e.g.
    ["Mon 9:00-12:00", "Thu 10:00-12:00"] """
    names = get_day_names('abbreviated', locale=get_locale())
    return [f'{names[day - 1].strip(".").capitalize()} {short_time(start)}-{short_time(end)}'
        for day, start, end in lessons]

def write_schedule(lessons: list) -> str:
    """ Return the text of the lessons, [(day, start, end)], in the language of the user, which
    parse_schedule() reads, e.g. "Mon 9:00-12:00, Thu 10:00-12:00" """
    return ', '.join(write_lessons(lessons))
