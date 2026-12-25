""" The résumé of a user as its page shows it (templates/resume.html): what they wrote
(resumes/resume.py), with its dates as texts, and the courses that VygOJ knows that they took and
taught (resumes/course_records.py) """
import datetime

from babel.dates import format_skeleton
from flask_babel import get_locale, gettext

from resumes.course_records import (CourseRecord, assistantships, courses_taken,
    courses_taught)
from resumes.resume import entry_order

def month_text(date: datetime.date) -> str:
    """ Return the month and year of the date in the language of the user, e.g. Mar 2026 """
    return format_skeleton('yMMM', date, locale=get_locale())

def date_text(entry: dict, name: str) -> str:
    """ Return the start or the end of an entry of the résumé, e.g. Mar 2019, 2019 without month,
    or an empty text without it """
    year, month = entry.get(f'{name}_year'), entry.get(f'{name}_month')
    if year and month:
        return month_text(datetime.date(year, month, 1))
    return str(year or '')

def period_text(entry: dict) -> str:
    """ Return the dates of an entry of the résumé, e.g. Mar 2019 – Dec 2021. One without an end
    goes on, and one that starts and ends at once has one date """
    start, end = date_text(entry, 'start'), date_text(entry, 'end')
    if start and not end:
        end = gettext('present')
    return ' – '.join(dict.fromkeys(text for text in (start, end) if text))

def with_periods(entries: list) -> list:
    """ Return the entries of the résumé with their dates as the text that the pages show """
    return [{ **entry, 'period': period_text(entry) } for entry in entries]

def record_view(record: CourseRecord) -> dict:
    """ Return a course that the user took or taught as the tables of the résumé show it. One
    without dates shows its term as its start, e.g. 2026-I """
    section, course = record.section, record.course
    credit_count = course.credits if course else None
    return {
        'start': month_text(section.start_date) if section.start_date else section.period(),
        'end': month_text(section.end_date) if section.end_date else '',
        'course': course,
        'title': (course.title if course else '') or section.course.name,
        'place': section.place(),
        'credits': '' if credit_count is None else f'{credit_count:g}',
        'number': section.padded_number(),
        'ended': record.ended(),
        'grade': record.grade,
    }

def taught_view(record: CourseRecord) -> dict:
    """ Return a course that the user taught as its table shows it. One that started and has no end
    date, e.g. an indefinite one, goes on, which no other column of the table tells """
    view = record_view(record)
    if not record.section.end_date and record.section.has_started():
        view['end'] = gettext('(in progress)')
    return view

def resume_view(user_id: int, content: dict, shows_record: bool = True) -> dict:
    """ Return the fields of the résumé of the user for its template, from its content, with their
    academic record only if it is shown """
    # The sections where the user was an assistant are work experience too, if they show them
    shown = [entry for assistant, entry in assistantships(user_id) if assistant.shown]
    experience = sorted([*content.get('experience', []), *shown], key=entry_order)
    return { **content,
        'education': with_periods(content.get('education', [])),
        'experience': with_periods(experience),
        'courses_taken': [record_view(record) for record in courses_taken(user_id)]
            if shows_record else [],
        'courses_taught': [taught_view(record) for record in courses_taught(user_id)] }
