""" The schedules of the sections as people write them (#249): the days and times that are read, in
the languages of the interface and with the letters of the days, the texts that are not schedules,
and the ones that the pages show, which are read again """
import datetime

import pytest
from flask_babel import force_locale

import conftest
from courses.section_schedule import (MAX_LESSONS, ScheduleError, find_day, parse_schedule,
    write_schedule)

app = conftest.app

def lessons(*times) -> list:
    """ Return lessons as parse_schedule() from (day, start, end), with the times as texts """
    return [(day, datetime.time.fromisoformat(start), datetime.time.fromisoformat(end))
        for day, start, end in times]

@pytest.mark.parametrize('text, expected', [
    ('', []), (' , ', []),
    ('Lun 9:00-12:00, Jue 10:00-12:00', [(1, '09:00', '12:00'), (4, '10:00', '12:00')]),
    ('L 10-11:50/ J 9-11:50', [(1, '10:00', '11:50'), (4, '09:00', '11:50')]),
    # The hyphen joins two days, it is not a range
    ('K-V 17-18:50', [(2, '17:00', '18:50'), (5, '17:00', '18:50')]),
    ('kv 17 – 18:50', [(2, '17:00', '18:50'), (5, '17:00', '18:50')]),
    ('M 7-9; m 13-15', [(3, '07:00', '09:00'), (3, '13:00', '15:00')]),
    ('Miércoles y SÁBADO 07:00 a 08:50.', [(3, '07:00', '08:50'), (6, '07:00', '08:50')]),
    ('Sun 8-9 and Tuesday 10 to 11', [(2, '10:00', '11:00'), (7, '08:00', '09:00')]),
    # One lesson after the other
    ('D 8-10, D 10-12', [(7, '08:00', '10:00'), (7, '10:00', '12:00')])])
def test_read_schedules(text: str, expected: list):
    """ The lessons are read in the order of the week """
    assert parse_schedule(text) == lessons(*expected)

@pytest.mark.parametrize('text', ['L', 'L 9', '9-10', 'L 10-9', 'L 9-9', 'xx 9-10', 'L 24-25',
    'L 9-9:60', 'L 9-10 5', 'L 9-10 V', 'L 9-11, L 10-12', 'Lun lun 9-10', 'L 9-100', 'por definir',
    '<b>L</b> 9-10', 'L 9-10' * MAX_LESSONS, ', '.join(f'{day} {hour}-{hour + 1}'
        for day in 'LK' for hour in range(7, 15))])
def test_other_texts(text: str):
    """ What is not a schedule, or has lessons at once, or too many, is refused """
    with pytest.raises(ScheduleError):
        parse_schedule(text)

def test_days():
    """ A day is found by the first letters of its name, if they are not of another one """
    assert [find_day(word) for word in ('ma', 'mar', 'martes', 'mi', 'th', 'thurs')] == \
        [2, 2, 2, 3, 4, 4]
    assert [find_day(word) for word in ('m', 't', 'lunar', 'x', '')] == [None] * 5

@pytest.mark.parametrize('language, text', [
    ('es', 'Mar 17:00-18:50, Mié 9:05-10:00, Sáb 7:00-9:00'),
    ('en', 'Tue 17:00-18:50, Wed 9:05-10:00, Sat 7:00-9:00')])
def test_shown_schedules(language: str, text: str):
    """ The pages show the schedule in the language of the user, and the form reads it again """
    times = lessons((2, '17:00', '18:50'), (3, '09:05', '10:00'), (6, '07:00', '09:00'))
    with app.test_request_context(), force_locale(language):
        assert write_schedule(times) == text
        assert parse_schedule(text) == times
        assert write_schedule([]) == ''
