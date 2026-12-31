""" The résumés of the users: their form in the preferences, with its checks, the page where each
one reads theirs, what VygOJ adds to it, the courses that the user took and taught, and its public
link, which anyone opens. See "Résumés" in design/readme.adoc """
import datetime
import json
import re

import pytest

import conftest
import support
from test_avatars import choose
from courses.course_section import CourseSection
from db import db
from forms import clean_line, clean_text, is_website
from resumes.resume import Resume, changed_fields, entry_order
from resumes.resume_form import MAX_CONTACTS, MAX_ENTRIES, MAX_LINE_LENGTH, MAX_TEXT_LENGTH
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
        return Resume.of_user(user.id).content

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
    assert support.cells(page, 'course', 'th')[1:] == [
        'Programming I Test Institute, Sede Central']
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

@pytest.mark.parametrize('dates, shown', [
    ({ 'start_date': datetime.date(2026, 3, 9) }, ('Mar 2026', '(in progress)')),
    ({ 'start_date': datetime.date(2026, 3, 9), 'end_date': datetime.date(2026, 7, 4) },
        ('Mar 2026', 'Jul 2026')),
    ({ 'start_date': datetime.date(2090, 3, 13) }, ('Mar 2090', '')),
    ({}, ('', '(in progress)'))])
def test_dates_of_the_courses_taught(client, student, professor, course_repo, dates, shown): # pylint: disable=unused-argument,too-many-arguments,too-many-positional-arguments
    """ A course without an end date goes on once it started """
    support.enroll(app, student, support.add_section(app, duration='indefinite', weeks=None,
        year=0, term='', **dates))
    client.login(professor)
    page = client.get('/user/resume')
    assert (support.cells(page, 'start'), support.cells(page, 'end')) == ([shown[0]], [shown[1]])

def test_deleting_the_user_deletes_the_resume(student):
    """ The résumé of a user goes with them """
    store(student, CONTENT)
    with app.app_context():
        db.session.execute(db.delete(User).filter_by(id=student.id))
        db.session.commit()
    assert support.count(app, Resume) == 0

# Sharing ------------------------------------------------------------------------------------------

def public_link(client) -> str | None:
    """ Return the path of the public link that the preferences show, or None without link """
    match = re.search(r'/resume/[0-9a-f]{32}', client.get('/user').text)
    return match and match[0]

def set_link(client, action: str) -> str | None:
    """ Press a button of the public link, and return its path, or None without link """
    response = client.post('/user/resume/link', data={ 'action': action })
    assert (response.status_code, response.headers['Location']) == (302, '/user#sharing')
    return public_link(client)

def share(client, *boxes, content: dict = None, roles: tuple = ()):
    """ Save the form of the résumé with the given boxes marked, the ones of the roles, and the
    stored content, which the form has """
    fields = {}
    for name, value in (content or {}).items():
        rows = enumerate(value) if isinstance(value, list) else ()
        fields.update({ f'{name}-{index}': row for index, row in rows if isinstance(row, str) })
        fields.update({ f'{name}-{index}-{key}': text for index, row in rows
            if isinstance(row, dict) for key, text in row.items() })
        if isinstance(value, str):
            fields[name] = value
    response = client.post('/user/resume', data={ **fields, 'shared_roles': list(roles),
        **{ f'shows_{name}': 'y' for name in boxes } })
    assert (response.status_code, response.headers['Location']) == (302, SAVED)

def test_public_link(client, student, log_events):
    """ Visitors open the link until its user changes or disables it, and see what they wrote, but
    for their phones and address, and never their username """
    store(student, CONTENT)
    client.login(student)
    assert '/resume/' not in client.get('/user').text.replace('/user/resume', '')
    link = set_link(client, 'change')
    client.logout()
    response = client.get(link)
    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'no-store'
    assert 'noindex' in response.headers['X-Robots-Tag']
    for text in (student.fullname, 'ann@example.com', 'example.com/ann?q=1', 'Master',
            'Li, A. (2023). Processes.'):
        assert text in response.text
    for text in ('2511-0000', 'San José', '/user#resume', 'Academic record'):
        assert text not in response.text
    client.login(student)
    share(client, 'avatar', 'contact', content=CONTENT)
    assert public_link(client) == link
    page = client.get(link).text
    assert '2511-0000' in page and 'San José' in page
    new_link = set_link(client, 'change')
    assert new_link != link
    assert client.get(link).status_code == 404
    assert client.get(new_link).status_code == 200
    assert set_link(client, 'disable') is None
    assert client.get(new_link).status_code == 404
    # The log tells what the user did, and that someone opened the résumé, never the link
    assert [event['data'] for event in log_events('resume_link')] == [
        { 'action': action, 'shared_with': [], 'shows': shows }
        for action, shows in (('change', ['avatar']), ('save', ['avatar', 'contact']),
            ('change', ['avatar', 'contact']), ('disable', ['avatar', 'contact']))]
    visits = [event for event in log_events('visit') if event['path'] == '/resume']
    assert [event['data'] for event in visits] == [{ 'resume_user_id': student.id }] * 3
    assert not any(link[8:] in json.dumps(event) for event in log_events())

def test_one_form_saves_everything(client, student, log_events):
    """ The button of the form saves what the user wrote and with whom they share it, and the log
    has an event of each one that changed. The buttons of the link change nothing else """
    client.login(student)
    def shared() -> tuple:
        """ Return the roles and the boxes that are stored """
        with app.app_context():
            return tuple(Resume.of_user(student.id).sharing().values())
    share(client, 'contact', content={ 'others': 'English' }, roles=('student', 'staff'))
    assert content_of(student) == { 'others': 'English' }
    assert shared() == (['staff', 'student'], False, True, False)
    events = [event['event'] for event in log_events('resume_edit', 'resume_link')]
    assert events == ['resume_edit', 'resume_link']
    assert log_events('resume_link')[0]['data'] == { 'action': 'save',
        'shared_with': ['staff', 'student'], 'shows': ['contact'] }
    # Without changes, and with changes of only one of them
    for content, event in (('English', []), ('Spanish', ['resume_edit'])):
        share(client, 'contact', content={ 'others': content }, roles=('student', 'staff'))
        events += event
        assert [event['event'] for event in log_events('resume_edit', 'resume_link')] == events
    for action in ('change', 'disable'):
        set_link(client, action)
        assert content_of(student) == { 'others': 'Spanish' }
        assert shared() == (['staff', 'student'], False, True, False)

def test_errors_keep_the_marked_boxes(client, student):
    """ A field with an error saves nothing, also with whom the user shares the résumé, and the
    form comes back with the boxes as they marked them """
    client.login(student)
    response = client.post('/user/resume', data={ 'phones-0': 'call me', 'shows_record': 'y',
        'shared_roles': ['professor'] })
    assert response.status_code == 200 and support.count(app, Resume) == 0
    checked = [tag for tag in re.findall('<input[^>]*>', response.text) if ' checked' in tag]
    names = [re.search('name="?([a-z_]+)', tag)[1] for tag in checked]
    assert [name for name in names if name.startswith(('shared', 'shows'))] == ['shared_roles',
        'shows_record']

def test_invalid_links(client, student):
    """ Links that nobody made are not found, and the forms take only their buttons and roles """
    client.login(student)
    for link in ('/resume/None', f'/resume/{"0" * 32}', f'/resume/{"A" * 32}',
            f'/resume/{"0" * 32}/photo.avif', '/resume/x/photo.avif'):
        assert client.get(link).status_code == 404
    for data in ({ 'action': 'show' }, { 'action': 'save' }, {}):
        assert client.post('/user/resume/link', data=data).status_code == 400
    for roles in (['admin'], ['student', 'x']):
        response = client.post('/user/resume', data={ 'shared_roles': roles })
        assert response.status_code == 200 and 'was not saved' in response.text
    assert support.count(app, Resume) == 0

def test_public_academic_record(client, student, course_repo):
    """ The public page has the academic record only if its user wants """
    with_credits(course_repo, 4)
    support.enroll(app, student, support.add_section(app, end_date=day(-1)))
    client.login(student)
    for boxes, shown in (((), False), (('record',), True)):
        share(client, *boxes)
        page = client.get(set_link(client, 'change'))
        assert (support.cells(page, 'credits') == ['4']) == shown
        assert ('Academic record' in page.text) == shown

def test_links_to_the_courses_taught(client, professor, student, admin, make_user, course_repo): # pylint: disable=unused-argument,too-many-arguments,too-many-positional-arguments
    """ The courses taught are links for the users who may enter them, also in the public page: the
    professor and the administrators in the section of the row, and the students in their own """
    sections = [support.add_section(app, number=number) for number in (1, 2)]
    support.enroll(app, make_user('old'), sections[0])
    support.enroll(app, student, sections[1])
    def links(url: str) -> list:
        """ Return the URLs of the courses of the résumé, in the order of its rows """
        page = client.get(url)
        assert support.cells(page, 'course', 'th')[1:] == [
            'Programming I Test Institute'] * 2
        return re.findall(r'href="?(/course/[^" >]*)', page.text.partition('<main')[2])
    client.login(professor)
    chosen = [f'/course/CI0112?section={section_id}' for section_id in reversed(sections)]
    assert links('/user/resume') == chosen
    assert client.get(chosen[0]).status_code == 200
    link = set_link(client, 'change')
    assert links(link) == chosen
    client.logout()
    assert not links(link)
    for user, urls in ((admin, chosen), (student, ['/course/CI0112'] * 2),
            (make_user('other'), [])):
        client.login(user)
        assert links(link) == urls, user.username

def test_public_photo(client, student):
    """ The photo is public only through the link, while its user shows it """
    client.login(student)
    choose(client, student)
    link = set_link(client, 'change')
    client.logout()
    assert f'{link}/photo.avif' in client.get(link).text
    response = client.get(f'{link}/photo.avif')
    assert (response.status_code, response.mimetype) == (200, 'image/avif')
    assert response.headers['Cache-Control'] == 'no-store'
    # The URL of the avatar still needs a session
    with app.app_context():
        guid = db.session.get(User, student.id).avatar_guid
    assert guid not in client.get(link).text
    assert client.get(f'/user/avatar/{guid}/large.avif').status_code == 404
    client.login(student)
    share(client)
    assert public_link(client) == link
    client.logout()
    assert client.get(f'{link}/photo.avif').status_code == 404
    assert 'photo.avif' not in client.get(link).text

def test_suspended_users_have_no_public_resume(client, student):
    """ The link of a suspended user does not work until they are activated again """
    client.login(student)
    link = set_link(client, 'change')
    client.logout()
    for status, code in (('suspended', 404), ('active', 200)):
        with app.app_context():
            db.session.get(User, student.id).status = status
            db.session.commit()
        assert client.get(link).status_code == code

def test_administrators_hide_the_public_resume(client, student, admin, log_events):
    """ An administrator hides the public page of a user, who cannot show it again, also with a
    new link, and only administrators open it then """
    url = f'/admin/users/{student.id}'
    fields = { 'fullname': student.fullname, 'email': '', 'roles': 'student', 'status': 'active' }
    client.login(admin)
    assert 'hides_resume' not in client.get(url).text
    # Without a public page there is nothing to hide
    client.post(url, data={ **fields, 'hides_resume': 'y' })
    assert not log_events('user_update')
    client.logout()
    client.login(student)
    link = set_link(client, 'change')
    client.logout()
    client.login(admin)
    assert link in client.get(url).text
    client.post(url, data={ **fields, 'hides_resume': 'y' })
    assert log_events('user_update')[0]['data'] == { 'username': student.username,
        'changes': { 'resume_hidden': [False, True] } }
    assert client.get(link).status_code == 200
    client.logout()
    assert client.get(link).status_code == 404
    client.login(student)
    assert 'An administrator hid your résumé' in client.get('/user').text
    new_link = set_link(client, 'change')
    assert client.get(new_link).status_code == 404
    # The user still reads and changes their résumé
    assert client.get('/user/resume').status_code == 200
    client.logout()
    client.login(admin)
    client.post(url, data=fields)
    client.logout()
    assert client.get(new_link).status_code == 200

def shared_url(user: support.TestUser) -> str:
    """ Return the URL of the résumé of the user for the users with whom they share it """
    return f'/user/{user.id}/resume'

@pytest.fixture(name='viewers')
def fixture_viewers(make_user) -> dict:
    """ A user of each role, by its name """
    return { role: make_user(f'the_{role}', roles=(role,))
        for role in ('student', 'assistant', 'professor', 'staff', 'admin') }

@pytest.mark.parametrize('roles, readers', [((), ()), (('student',), ('student', 'assistant')),
    (('professor',), ('professor',)), (('staff',), ('staff',)),
    (('staff', 'professor', 'student'), ('student', 'assistant', 'professor', 'staff'))])
def test_share_with_roles(client, student, viewers, roles, readers):
    """ Only the users of the marked roles open the résumé, and the page of its user, which links
    it. The administrators do if it is shared with somebody. The others get 403 without the name """
    client.login(student)
    share(client, roles=roles)
    readers += ('admin',) if roles else ()
    for role, viewer in viewers.items():
        client.login(viewer)
        page, resume = client.get(f'/user/{student.id}'), client.get(shared_url(student))
        assert resume.status_code == (200 if role in readers else 403), role
        assert page.status_code == (200 if role in (*readers, 'admin') else 403), role
        assert (shared_url(student) in page.text) == (role in readers), role
        if role not in (*readers, 'admin'):
            assert student.fullname not in page.text + resume.text
        elif role != 'admin':
            # Sharing the résumé tells nothing else of the user. The header has the username of
            # who opens the page
            assert 'class=username' not in page.text.partition('<main')[2]
            assert 'Courses taken' not in page.text

def test_contents_of_the_shared_resume(client, student, professor, course_repo, log_events):
    """ The users of VygOJ see the résumé never with its phones nor address, though the public page
    has them, and with the photo and the academic record only if its user includes them. The page
    does not tell the public link """
    assert course_repo
    support.enroll(app, student, support.add_section(app))
    store(student, CONTENT)
    client.login(student)
    choose(client, student)
    share(client, 'contact', content=CONTENT, roles=('professor',))
    link = set_link(client, 'change')
    assert '2511-0000' in client.get(link).text
    client.login(professor)
    response = client.get(shared_url(student))
    assert response.headers['Cache-Control'] == 'no-store'
    for text in (student.fullname, 'ann@example.com', 'Li, A. (2023). Processes.'):
        assert text in response.text
    for text in ('2511-0000', 'San José', 'Academic record', '/large.avif', link):
        assert text not in response.text
    # Only the menu of the header links the résumé of who opens the page
    assert '/user#resume' not in response.text.partition('<main')[2]
    client.login(student)
    share(client, 'contact', 'avatar', 'record', content=CONTENT, roles=('professor',))
    # The user reads it as the others do
    for viewer in (student, professor):
        client.login(viewer)
        page = client.get(shared_url(student)).text
        assert '/large.avif' in page and 'Academic record' in page and '2511-0000' not in page
    visits = [event for event in log_events('visit') if event['path'] == shared_url(student)]
    assert [(event['user'], event['data']) for event in visits] == [(user.username,
        { 'resume_user_id': student.id }) for user in (professor, student, professor)]
    assert log_events('resume_link')[-1]['data'] == { 'action': 'save',
        'shared_with': ['professor'], 'shows': ['avatar', 'contact', 'record'] }

def test_photo_of_who_shares_the_resume(client, student, make_user):
    """ Who only sees the résumé of a user sees their photo in their page if it has the photo """
    other = make_user('other')
    client.login(student)
    choose(client, student)
    for boxes in ((), ('avatar',)):
        client.login(student)
        share(client, *boxes, roles=('student',))
        client.login(other)
        page = client.get(f'/user/{student.id}').text.partition('<main')[2]
        assert ('/large.avif' in page) == bool(boxes)

def test_stop_sharing(client, student, viewers, admin):
    """ The résumé is not shared anymore when its user unmarks the role, when they are suspended, or
    when an administrator hides it, who still reads it, and visitors never open it """
    def status(viewer) -> int:
        """ Return the status of the answer to the user """
        client.login(viewer)
        return client.get(shared_url(student)).status_code
    client.login(student)
    share(client, roles=('student',))
    assert status(viewers['student']) == 200
    client.logout()
    assert client.get(shared_url(student)).headers['Location'].startswith('/user?next=')
    client.login(student)
    share(client, roles=('staff',))
    assert (status(viewers['student']), status(viewers['staff'])) == (403, 200)
    fields = { 'fullname': student.fullname, 'email': '', 'roles': 'student' }
    for changes, code in (({ 'status': 'suspended' }, 403), ({ 'status': 'active' }, 200),
            ({ 'status': 'active', 'hides_resume': 'y' }, 403)):
        client.login(admin)
        assert shared_url(student) in client.get(f'/admin/users/{student.id}').text
        client.post(f'/admin/users/{student.id}', data={ **fields, **changes })
        assert (status(viewers['staff']), status(admin)) == (code, 200), changes
    client.login(student)
    assert 'An administrator hid your résumé' in client.get('/user').text

def test_page_of_who_does_not_share(client, student):
    """ The page of the user tells them how to share their résumé, or shows it as the others see
    it """
    client.login(student)
    page = client.get(f'/user/{student.id}').text
    assert '/user#sharing' in page and shared_url(student) not in page
    share(client, roles=('student',))
    page = client.get(f'/user/{student.id}').text
    assert '/user#sharing' not in page and shared_url(student) in page
