""" The header of every page: the name of the site or the path to the page, the menu of the user
with all their roles, the site settings of the administrators, and the color scheme that the user
chooses in it. See "Header of the site" in design/readme.adoc """
import html
import re

import pytest

import conftest
from db import db
from users import User

app = conftest.app

def header(client, url: str = '/') -> str:
    """ Return the HTML of the header of the page, unescaped """
    return html.unescape(re.search(r'<header class="?site_header.*?</header>',
        client.get(url).text, re.DOTALL)[0])

def element_text(page: str, name: str) -> str | None:
    """ Return the text of the element of the header with the class, or None without it """
    match = re.search(rf'<(\w+) class="?{name}"?[^>]*>(.*?)</\1>', page, re.DOTALL)
    return match[2].strip() if match else None

def menu_links(page: str, name: str) -> list:
    """ Return the URLs of the links of the menu of the header, none without the menu """
    menu = page.partition(f'id={name}')[2] or page.partition(f'id="{name}"')[2]
    return re.findall(r'<a href="?([^" >]+)', re.split('<form|</nav>', menu)[0])

def saved_scheme(username: str) -> str:
    """ Return the color scheme of the user in the database """
    with app.app_context():
        return db.session.scalar(db.select(User.color_scheme).filter_by(username=username))

# Site and path ------------------------------------------------------------------------------------

def test_name_of_the_site_and_path(client, student):
    """ The home page, and the ones without a path nor a title, show the name of the site. The
    others show their path, or their title, and keep the name, their h1, for screen readers. The
    logo goes to the home page """
    client.login(student)
    for url in ('/', '/help', '/missing'):
        page = header(client, url)
        assert re.search(r'<h1>Vygotsky Online Judge</h1>', page), url
        assert 'breadcrumbs' not in page
    page = header(client, '/user')
    assert re.search(r'<h1 class="?hidden_label"?>Vygotsky Online Judge</h1>', page)
    assert element_text(page, 'current') == 'User preferences'
    assert re.search(r'<a class="?home"? href="?/"? title="?Home', page)

# User ---------------------------------------------------------------------------------------------

def test_menu_of_the_user(client, make_user):
    """ The menu has the full name of the user, all their roles, from the lowest to the highest,
    and their username. Its button takes the look of the highest one """
    user = make_user('ann@example.com', roles=('admin', 'student'), fullname='Ann Li O\'Neil')
    client.login(user)
    page = header(client)
    assert element_text(page, 'name') == 'Ann Li O\'Neil'
    assert element_text(page, 'roles') == 'Student, Administrator'
    assert element_text(page, 'username') == 'ann@example.com'
    assert re.search(r'data-role="?admin\b', page)
    assert menu_links(page, 'user_menu') == [f'/user/{user.id}', '/user#resume', '/user']

def test_menu_of_a_user_without_name(client, make_user):
    """ A user without full name, or without roles, is shown by their username, once, as a
    student """
    client.login(make_user('bob', roles=(), fullname=''))
    page = header(client)
    assert (element_text(page, 'name'), element_text(page, 'roles')) == ('bob', 'Student')
    assert element_text(page, 'username') is None

def test_menus_of_visitors(client):
    """ Visitors have the link to log in, the menu of units, and the search, only of units, whose
    panel has a button that closes it. They need no button of a narrow window """
    page = header(client)
    assert re.search(r'<a class="?shortcut login"? href="?/user\b', page) and 'Login' in page
    assert re.findall(r'popovertarget="?(\w+)', page) == ['units_menu', 'site_search',
        'site_search']
    assert 'placeholder="Search academic units"' in page
    assert '/logout' not in page and 'csrf' not in page

def test_menus_of_the_education(client, student, professor, admin):
    """ Every logged user has the menus of courses and units, whose lists come later, without the
    script only with the link to all of them, and the button of a narrow window """
    for user in (student, professor, admin):
        client.login(user)
        page = header(client)
        assert menu_links(page, 'courses_menu')[:1] == ['/']
        assert menu_links(page, 'units_menu')[:1] == ['/institutions']
        settings = ['settings_menu'] if user is admin else []
        assert re.findall(r'popovertarget="?(\w+)', page) == ['courses_menu', 'units_menu',
            *settings, 'site_search', 'user_menu', 'site_menus', 'site_search']
        assert 'placeholder="Search courses, problems, pages, and units"' in page

@pytest.mark.parametrize('url', ['/help', '/missing', '/user'])
def test_every_page_knows_the_user(client, student, url):
    """ The help and the pages of errors, which do not depend on the user, have their menu, their
    font, and their color scheme too """
    with app.app_context():
        db.session.execute(db.update(User).filter_by(username=student.username)
            .values(color_scheme='dark'))
        db.session.commit()
    client.login(student)
    client.get('/')
    page = client.get(url).text
    assert 'user_menu' in page and 'shortcut login' not in page
    assert re.search(r'<html[^>]* data-color-scheme="?dark', page)

# Site settings ------------------------------------------------------------------------------------

def test_site_settings_are_only_for_administrators(client, admin, professor, make_user):
    """ Administrators have the site settings in any page. Other users have not, and nothing
    measures the disk for them """
    client.login(admin)
    for url in ('/', '/help'):
        assert menu_links(header(client, url), 'settings_menu') == ['/admin/users',
            '/admin/reports', '/admin/monitor', '/admin/log', '/admin/submissions'], url
    for user in (professor, make_user('dean', roles=('professor', 'staff'))):
        client.login(user)
        page = header(client)
        assert 'settings_menu' not in page and '/admin/' not in page

# Color scheme -------------------------------------------------------------------------------------

def test_color_scheme_is_saved(client, student, log_events):
    """ The scheme chosen in the header is saved for the next pages and sessions, and logged once,
    without the other preferences """
    client.login(student)
    for _ in range(2):
        assert client.post('/user/color-scheme', data={ 'color_scheme': 'dark' }).status_code == 204
    assert saved_scheme(student.username) == 'dark'
    assert [event['data'] for event in log_events('preferences')] == [{ 'color_scheme': 'dark' }]
    page = client.get('/').text
    assert re.search(r'<html[^>]* data-color-scheme="?dark', page)
    assert re.search(r'value="?dark"?[^>]* checked', page)
    client.post('/user/color-scheme', data={ 'color_scheme': 'default' })
    assert 'data-color-scheme' not in client.get('/').text.partition('>')[0]

def test_color_scheme_reaches_the_other_sessions(client, student):
    """ A scheme chosen in another browser is the one of this session too """
    client.login(student)
    client.get('/')
    with app.app_context():
        db.session.execute(db.update(User).filter_by(username=student.username)
            .values(color_scheme='light'))
        db.session.commit()
    assert re.search(r'<html[^>]* data-color-scheme="?light', client.get('/').text)

@pytest.mark.parametrize('data', [{}, { 'color_scheme': 'blue' }, { 'color_scheme': '' }])
def test_unknown_color_schemes_are_rejected(client, student, data):
    """ Only the schemes of the site are saved """
    client.login(student)
    assert client.post('/user/color-scheme', data=data).status_code == 400
    assert saved_scheme(student.username) == 'default'

def test_color_scheme_needs_a_session(client):
    """ Visitors save nothing. The answer is JSON, not the login page """
    response = client.post('/user/color-scheme', data={ 'color_scheme': 'dark' })
    assert response.status_code == 401 and response.json['error']
