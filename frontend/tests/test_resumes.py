""" The résumés of the users: their form in the preferences, with its checks, the page where each
one reads theirs, and what VygOJ adds to it, the courses that the user took and taught. See
"Résumés" in design/readme.adoc """
import datetime
import json

import pytest

import conftest
import support
from courses.course_section import CourseSection
from db import db
from resumes.resume import Resume, changed_fields, entry_order
from resumes.resume_form import (MAX_CONTACTS, MAX_ENTRIES, MAX_LINE_LENGTH, MAX_TEXT_LENGTH,
    clean_line, clean_text, is_website)
from users import Progress, User

app = conftest.app
SAVED = '/user#resume'

# A whole résumé, as the form sends it, with its rows out of order and empty ones between them
FIELDS = {
    'phones-0': ' +506 2511-0000 ext. 8000 ', 'phones-1': '', 'phones-2': '(506) 8888.0000',
    'emails-0': 'ann@example.com', 'websites-0': 'https://example.com/ann?q=1',
    'address': 'San José\r\nCosta Rica', 'summary': 'Concurrency\x00 and <b>education</b>',
    'education-0-start_year': '2015', 'education-0-start_month': '3',
    'education-0-end_year': '2019', 'education-0-end_month': '12',
    'education-0-title': 'Bachelor', 'education-0-institution': 'UCR',
    'education-1-start_month': '0', 'education-1-title': ' ',
    'education-4-start_year': '2020', 'education-4-title': 'Master',
    'education-4-details': 'With honors',
    'experience-0-role': 'Developer', 'experience-0-organization': 'ACME',
    'publications-0': 'Li, A. (2024). Threads.', 'publications-1': 'Li, A. (2023). Processes.',
    'others': 'English',
}
CONTENT = {
    'phones': ['+506 2511-0000 ext. 8000', '(506) 8888.0000'], 'emails': ['ann@example.com'],
    'websites': ['https://example.com/ann?q=1'], 'address': 'San José\nCosta Rica',
    'summary': 'Concurrency and <b>education</b>',
    'education': [{ 'start_year': 2020, 'title': 'Master', 'details': 'With honors' },
        { 'start_year': 2015, 'start_month': 3, 'end_year': 2019, 'end_month': 12,
            'title': 'Bachelor', 'institution': 'UCR' }],
    'experience': [{ 'role': 'Developer', 'organization': 'ACME' }],
    'publications': ['Li, A. (2024). Threads.', 'Li, A. (2023). Processes.'],
    'others': 'English',
}

def content_of(user: support.TestUser) -> dict:
    """ Return the stored content of the résumé of the user """
    with app.app_context():
        return Resume.content_of(user.id)

def store(user: support.TestUser, content: dict):
    """ Store the content of the résumé of the user """
    with app.app_context():
        Resume.store(user.id, content)
        db.session.commit()

@pytest.mark.parametrize('url, valid', [('https://example.com', True),
    ('https://www.example.com/~ann/?q=a#b', True), ('https://EXAMPLE.com', True),
    ('https://ñandú.cr', True), ('http://example.com', False), ('example.com', False),
    ('javascript:alert(1)', False), ('https://', False), ('https://localhost', False),
    ('https://127.0.0.1/', False), ('https://ann:pass@example.com', False),
    ('https://example.com@evil.com', False), ('https://example.com:8443', False),
    ('https://example.com/a b', False), ('https://example.com\\@evil.com', False),
    ('https://[::1', False), ('https://a..com', False)])
def test_websites(url, valid):
    """ Websites are https addresses of a host with a name """
    assert is_website(url) == valid

def test_clean_texts():
    """ Texts lose their control characters, and only the ones of several lines keep their ends """
    assert clean_line(' a\x00b\r\n c\t d ') == 'ab c d'
    assert clean_text(' a\r\nb\rc\x07\t ') == 'a\nb\nc'
    assert clean_text(None) == clean_line(None) == ''

def test_entry_order():
    """ The entries go from the newest to the oldest one, the ones that go on first, and the ones
    without dates last """
    entries = [{}, { 'end_year': 2020 }, { 'start_year': 2018, 'end_year': 2020, 'end_month': 5 },
        { 'start_year': 2001 }, { 'start_year': 2001, 'start_month': 6 }]
    assert sorted(entries, key=entry_order) == [entries[4], entries[3], entries[2], entries[1],
        entries[0]]

def test_changed_fields():
    """ The log has the names of the fields that changed, also the ones that were removed """
    assert not changed_fields(CONTENT, dict(CONTENT))
    assert changed_fields(CONTENT, { **CONTENT, 'phones': [], 'others': 'Spanish' }) == [
        'phones', 'others']

def test_save_resume(client, student, log_events):
    """ The résumé is stored without empty values, its entries the newest first, and the log has
    only the names of the fields that changed """
    client.login(student)
    response = client.post('/user/resume', data=FIELDS)
    assert (response.status_code, response.headers['Location']) == (302, SAVED)
    assert content_of(student) == CONTENT
    fields = list(CONTENT)
    assert [event['data'] for event in log_events('resume_edit')] == [{ 'fields': fields }]
    # Saving it again changes nothing
    client.post('/user/resume', data=FIELDS)
    assert len(log_events('resume_edit')) == 1
    # The form has the stored values
    page = client.get('/user').text
    for text in ('+506 2511-0000 ext. 8000', 'Master', 'With honors', 'Li, A. (2023). Processes.'):
        assert text in page
    # An empty form empties it
    client.post('/user/resume', data={})
    assert content_of(student) == {}
    assert log_events('resume_edit')[-1]['data'] == { 'fields': fields }

@pytest.mark.parametrize('fields, error', [
    ({ 'phones-0': 'call me' }, 'Write a phone number'),
    ({ 'phones-0': '1' * 33 }, 'Field cannot be longer'),
    ({ 'emails-0': 'ann' }, 'Write a valid email'),
    ({ 'websites-0': 'javascript:alert(1)' }, 'Write an address that starts with https://'),
    ({ 'websites-0': f'https://example.com/{"a" * MAX_LINE_LENGTH}' }, 'Field cannot be longer'),
    ({ 'summary': 'a' * (MAX_TEXT_LENGTH + 1) }, 'Field cannot be longer'),
    ({ 'education-0-institution': 'UCR' }, 'Write the title.'),
    ({ 'experience-0-start_year': '2020' }, 'Write the role.'),
    ({ 'education-0-title': 'Master', 'education-0-start_year': '1800' }, 'Write a year from 1900'),
    ({ 'education-0-title': 'Master', 'education-0-start_year': 'x' }, 'Not a valid integer'),
    ({ 'education-0-title': 'Master', 'education-0-end_month': '3' }, 'Write the year.'),
    ({ 'education-0-title': 'Master', 'education-0-end_month': '13' }, 'Not a valid choice'),
    ({ 'education-0-title': 'Master', 'education-0-start_year': '2020',
        'education-0-end_year': '2019' }, 'The end must not be before the start.'),
    ({ 'education-0-title': 'Master', 'education-0-start_year': '2020',
        'education-0-start_month': '5', 'education-0-end_year': '2020',
        'education-0-end_month': '4' }, 'The end must not be before the start.'),
    ({ f'phones-{number}': f'2511-000{number}' for number in range(MAX_CONTACTS + 1) },
        f'Write at most {MAX_CONTACTS} rows.'),
    ({ f'education-{number}-title': 'Master' for number in range(MAX_ENTRIES + 1) },
        f'Write at most {MAX_ENTRIES} rows.')])
def test_invalid_resume(client, student, fields, error):
    """ An invalid résumé is not stored: its tab shows it again with its errors, and the form of
    the preferences keeps its stored values """
    store(student, { 'others': 'English' })
    client.login(student)
    response = client.post('/user/resume', data={ 'address': 'My new address', **fields })
    assert response.status_code == 200
    assert error in response.text
    assert 'My new address' in response.text
    assert f'value="{student.fullname}"' in response.text.replace(f'value={student.fullname}',
        f'value="{student.fullname}"')
    assert content_of(student) == { 'others': 'English' }

def test_invalid_preferences_keep_the_resume(client, student):
    """ The errors of the preferences do not touch the résumé, which its tab still shows """
    store(student, CONTENT)
    client.login(student)
    response = client.post('/user', data={ 'email': student.username, 'fullname': ' ' })
    assert 'Type your full name' in response.text
    assert 'With honors' in response.text

def test_resume_needs_a_session(client):
    """ Visitors have no résumé: they log in first """
    for response in (client.get('/user/resume'), client.post('/user/resume', data=FIELDS)):
        assert response.status_code == 302
        assert '/user?next=' in response.headers['Location']

def test_read_resume(client, student):
    """ The page of the résumé has what the user wrote, escaped, with its dates, and without the
    empty sections """
    client.login(student)
    page = client.get('/user/resume').text
    assert 'Your résumé is empty.' in page
    assert 'Work experience' not in page
    store(student, CONTENT)
    page = client.get('/user/resume')
    # The minifier writes &gt; as >
    assert '&lt;b' in page.text and '<b>education' not in page.text
    assert support.cells(page, 'period', 'p') == ['2020 – present', 'Mar 2015 – Dec 2019']
    assert 'Academic record' not in page.text
    assert 'Courses taught' not in page.text
    # In the language of the user
    with client.session_transaction(base_url=support.BASE_URL) as session:
        session['user'] = { **session['user'], 'language': 'es' }
    page = client.get('/user/resume')
    assert support.cells(page, 'period', 'p') == ['2020 – actualidad', 'mar 2015 – dic 2019']

def day(days: int) -> datetime.date:
    """ Return the date some days after today """
    return datetime.date.today() + datetime.timedelta(days=days)

def with_credits(repo: support.CourseRepoBuilder, value) -> None:
    """ Set the credits of the sample course """
    catalog = { 'progra1': { **support.SAMPLE_CATALOG['progra1'], 'credits': value } }
    repo.commit({ 'vygoj.json': json.dumps(catalog) })

def test_academic_record(client, student, course_repo):
    """ The résumé has the courses of the user, with their credits, and their grade only once they
    ended """
    with_credits(course_repo, 4.5)
    section_id = support.add_section(app, start_date=datetime.date(2026, 3, 9), end_date=day(1),
        campus='Sede Central')
    support.enroll(app, student, section_id)
    with app.app_context():
        db.session.add(Progress(user_id=student.id, course='CI0112', section_code='2026b00001',
            evaluation='sum', grade=100))
        db.session.commit()
    client.login(student)
    page = client.get('/user/resume')
    assert support.cells(page, 'start') == ['Mar 2026']
    assert support.cells(page, 'credits') == ['4.5']
    assert support.cells(page, 'grade') == ['In progress']
    assert support.cells(page, 'course', 'th')[1:] == ['Programming I Sede Central']
    with app.app_context():
        db.session.get(CourseSection, section_id).end_date = day(-1)
        db.session.commit()
    grade = support.cells(client.get('/user/resume'), 'grade')[0]
    home = client.get('/').text
    assert grade.endswith('%') and grade != '0%'
    assert f'>{grade}</data>' in home

def test_courses_taught(client, student, professor, course_repo): # pylint: disable=unused-argument
    """ The résumé of a professor has only their sections with students, and the ones of a course
    without credits show none """
    with_credits(course_repo, 'four')
    sections = [support.add_section(app, number=number) for number in (1, 2)]
    support.enroll(app, student, sections[1])
    client.login(professor)
    page = client.get('/user/resume')
    assert support.cells(page, 'number') == ['002']
    assert support.cells(page, 'start') == ['2026-II']
    assert 'Academic record' not in page.text
    client.login(student)
    page = client.get('/user/resume')
    assert support.cells(page, 'credits') == ['']
    assert 'Courses taught' not in page.text

def test_deleting_the_user_deletes_the_resume(student):
    """ The résumé of a user goes with them """
    store(student, CONTENT)
    with app.app_context():
        db.session.execute(db.delete(User).filter_by(id=student.id))
        db.session.commit()
    assert support.count(app, Resume) == 0
