""" The type of the institutions, which their form requires and their pages show, and their
statistics: what counts of each kind, in the list of institutions and in the page of each one. See
"Statistics of the institutions" in design/readme.adoc """
import datetime
import re

import pytest

import conftest
import support
from test_academic_units import send
from db import db
from units.academic_unit import AcademicUnit
from units.institution_stats import InstitutionStats, institution_stats

app = conftest.app
TODAY = datetime.date.today()

def days_ago(days: int) -> datetime.date:
    """ Return the date of some days ago, or later with a negative number """
    return TODAY - datetime.timedelta(days=days)

def stats_of(institution_id: int) -> InstitutionStats:
    """ Return the statistics of the institution, the same ones for all of them and only for it """
    with app.app_context():
        stats = institution_stats()[institution_id]
        assert institution_stats(institution_id) == { institution_id: stats }
        return stats

def stats_in(client, institution_id: int) -> dict:
    """ Return the type and statistics that the page of the institution shows, by their names. The
    server leaves out the closing tags """
    page = client.get(f'/institutions/{institution_id}').text
    return dict(re.findall(r'<dt>([^<]*)(?:</dt>)?<dd>([^<]*)', page))

@pytest.fixture(name='plan_id')
def fixture_plan_id(units) -> int:
    """ The id of a study plan in force of ECCI with two courses, one of them of EF, and a slot """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '01', 'start_year': 2017 }])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('MA-0291', 'Cálculo', 4, 1, units['EF']), ('OPT-', 'Optativo', 3, 2)])
    return 1

# Types --------------------------------------------------------------------------------------------

@pytest.mark.parametrize('institution_type', ['', 'personal', 'Public'])
def test_institutions_need_a_type(client, admin, units, institution_type):
    """ The form of an institution, new or not, requires one of the types """
    client.login(admin)
    for url in ('/admin/institutions/new', f'/unit/{units["UNA"]}'):
        page = send(client, url, name='Mine', institution_type=institution_type)
        assert page.status_code == 200 and 'field_error' in page.text
    with app.app_context():
        assert AcademicUnit.find(units['UNA']).name == 'Universidad Nacional'

def test_types_are_shown(client, admin, units, log_events):
    """ The list and the page of an institution show its type, to visitors too, and its change is
    logged. The units inside it have none, whatever a request sends """
    client.login(admin)
    send(client, f'/unit/{units["UNA"]}', name='Universidad Nacional', acronym='UNA',
        institution_type='nonprofit')
    send(client, f'/unit/{units["FI"]}', name='Ingeniería', parent_id=units['UCR'],
        institution_type='private')
    assert log_events('academic_unit')[0]['data']['changes'] == {
        'institution_type': ['public', 'nonprofit'] }
    assert 'institution_type' not in client.get(f'/unit/{units["FI"]}').text
    client.logout()
    assert support.cells(client.get('/institutions'), 'institution_type') == ['Public',
        'Private non-profit']
    assert [stats_in(client, units[name]).get('Type') for name in ('UCR', 'UNA')] == ['Public',
        'Private non-profit']
    support.add_unit(app, 'Without type', institution_type=None)
    assert 'Type' not in stats_in(client, 8)

# Statistics ---------------------------------------------------------------------------------------

def test_empty_institutions(units):
    """ An institution without anything has its statistics too """
    assert stats_of(units['UCR']) == InstitutionStats(units=5)
    assert stats_of(units['UNA']) == InstitutionStats()

def test_professors(units, make_user):
    """ Each current professor with a public name counts once, whatever units they work in """
    ann, bob, eve, joe = (make_user(name, roles=['professor']) for name in ('ann', 'bob', 'eve',
        'joe'))
    for unit in ('ECCI', 'EIE', 'UNA'):
        support.add_professor(app, units[unit], ann)
    support.add_professor(app, units['EF'], bob, status='on_leave')
    support.add_professor(app, units['EF'], eve, status='retired')
    support.add_professor(app, units['EF'], joe)
    with app.app_context():
        db.session.execute(db.text("UPDATE users SET status = 'suspended' WHERE id = :id"),
            { 'id': joe.id })
        db.session.commit()
    assert stats_of(units['UCR']).professors == 2
    assert stats_of(units['UNA']).professors == 1

def test_degrees_and_courses(units, plan_id):
    """ The degrees and courses of the plans that are not in preparation count, each one once. The
    slots are not courses, nor the service and open courses degrees, but theirs are courses """
    assert plan_id
    assert stats_of(units['UCR'])[2:4] == (1, 2)
    # A degree in preparation, with a new course
    support.add_degree(app, units['EIE'], code='IE', plans=[{ 'code': '01' }])
    support.add_plan_courses(app, 2, [('IE-0101', 'Circuitos', 4, 1)])
    assert stats_of(units['UCR'])[2:4] == (1, 2)
    support.add_service_courses(app, units['EF'], [('MA-0291', 'Cálculo', 4, None),
        ('MA-0001', 'Precálculo', 0, None)])
    assert stats_of(units['UCR'])[2:4] == (1, 3)
    assert stats_of(units['UNA'])[2:4] == (0, 0)

@pytest.mark.parametrize('fields, counts', [
    ({ 'start_date': days_ago(500), 'end_date': days_ago(366) }, False),
    ({ 'start_date': days_ago(500), 'end_date': days_ago(365) }, True),
    ({ 'start_date': days_ago(500), 'end_date': days_ago(10), 'archive_date': days_ago(400) },
        False),
    ({ 'start_date': days_ago(10), 'end_date': days_ago(-90) }, True),
    ({ 'start_date': days_ago(-1), 'end_date': days_ago(-90) }, False),
    # Without an end, the weeks of the section tell it, and an indefinite one never ends
    ({ 'start_date': days_ago(700), 'end_date': None }, False),
    ({ 'start_date': days_ago(500), 'end_date': None }, True),
    ({ 'start_date': days_ago(700), 'end_date': None, 'duration': 'indefinite', 'weeks': None },
        True),
    # Without dates, its term tells when it starts
    ({ 'start_date': None, 'end_date': None, 'year': TODAY.year - 3 }, False),
    ({ 'start_date': None, 'end_date': None, 'year': TODAY.year, 'term': 'I' }, True),
    ({ 'start_date': None, 'end_date': None, 'year': TODAY.year + 1 }, False)])
def test_recent_sections(units, plan_id, make_user, fields, counts):
    """ The sections with lessons in the last year count, with their students """
    support.add_offer(app, plan_id)
    section_id = support.add_offered_section(app, 1, 'CI-0112', **{ 'weeks': 16, **fields })
    support.enroll(app, make_user('ann'), section_id)
    assert stats_of(units['UCR'])[4:] == ((1, 1) if counts else (0, 0))

def test_students(units, plan_id, make_user):
    """ Each student counts once, whatever sections they take, without the ones who withdrew. The
    offers in preparation have no sections yet """
    period = { 'start_date': days_ago(10), 'end_date': days_ago(-90) }
    support.add_offer(app, plan_id)
    support.add_offer(app, plan_id, is_published=False, term='II')
    sections = [support.add_offered_section(app, 1, 'CI-0112', number=number, **period)
        for number in (1, 2)]
    support.add_offered_section(app, 2, 'CI-0112', **period)
    ann, bob = make_user('ann'), make_user('bob')
    for user, section_id in ((ann, sections[0]), (ann, sections[1]), (bob, sections[1])):
        support.enroll(app, user, section_id)
    assert stats_of(units['UCR'])[4:] == (2, 2)
    with app.app_context():
        db.session.execute(db.text('UPDATE enrollments SET withdrawn_at = now() WHERE user_id ='
            ' :id'), { 'id': bob.id })
        db.session.commit()
    assert stats_of(units['UCR'])[4:] == (2, 1)

def test_pages_of_the_statistics(client, units, plan_id):
    """ Visitors see the statistics in the list of institutions and in the page of each one """
    assert plan_id
    page = client.get('/institutions')
    names = ('units', 'professors', 'degrees', 'courses', 'sections', 'students')
    assert [support.cells(page, f'stat {name}') for name in names] == [['5', '0'], ['0', '0'],
        ['1', '0'], ['2', '0'], ['0', '0'], ['0', '0']]
    assert stats_in(client, units['UCR']) == { 'Type': 'Public', 'Units': '5', 'Professors': '0',
        'Degrees': '1', 'Courses': '2', 'Sections': '0', 'Students': '0' }
