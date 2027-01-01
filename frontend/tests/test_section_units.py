""" The institution and the academic units that offer a section (src/courses/section_unit.py): the
pages that show them, and how the sections of each unit are counted. See "Sections" of "Academic
units" in design/readme.adoc """
import html
import re

import pytest
import sqlalchemy

import conftest
import support
from courses.course_section import CourseSection
from courses.section_unit import SectionUnit
from db import db
from units.academic_unit import AcademicUnit

app = conftest.app

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

def positions() -> list:
    """ Return the units of every section with their positions, in order """
    with app.app_context():
        return [(link.unit_id, link.position) for link in db.session.scalars(
            db.select(SectionUnit).order_by(SectionUnit.section_id, SectionUnit.position))]

# Pages --------------------------------------------------------------------------------------------

def test_pages_show_every_unit(client, student, professor, units, course_repo):
    """ The lists of sections and the header of the course show the units and the institution, each
    one with its website, by their acronyms when several units offer the section """
    assert course_repo
    with app.app_context():
        db.session.execute(sqlalchemy.text("UPDATE academic_units SET website = 'https://' ||"
            " lower(acronym) || '.example.com' WHERE acronym IN ('EIE', 'UCR')"))
        db.session.commit()
    section_id = support.add_section(app, unit_ids=[units['ECCI'], units['EIE']],
        campus='Sede Rodrigo Facio')
    support.enroll(app, student, section_id)
    client.login(professor)
    page = client.get('/')
    assert support.cells(page, 'campus') == ['ECCI, EIE, UCR, Sede Rodrigo Facio']
    assert 'Universidad de Costa Rica › Facultad de Ingeniería › Escuela de Eléctrica' \
        in html.unescape(page.text)
    client.login(student)
    page = client.get('/course/CI0112').text
    header = page.partition('<dd class=academic_unit')[2].partition('</dd>')[0]
    assert '<dt class=hidden_label>Academic units</dt>' in page
    assert ' '.join(re.sub('<[^>]*>', '', header.partition('>')[2]).split()) == 'ECCI, EIE, UCR'
    assert re.findall('href="?([^" >]*)', header) == ['https://eie.example.com',
        'https://ucr.example.com']

@pytest.mark.parametrize('fields, label', [({ 'unit_ids': ['ECCI'] }, 'Academic unit'),
    ({ 'institution_id': 'UCR' }, 'Institution')])
def test_label_of_the_header(teaching, units, fields, label):
    """ The header tells whether an academic unit or the institution itself offers the section """
    section_id = support.add_section(app, **{ name: units[value] if isinstance(value, str)
        else [units[item] for item in value] for name, value in fields.items() })
    page = teaching.get(f'/section/{section_id}').text.partition('class=summary')[2]
    labels = re.findall('<dt class=hidden_label>([^<]*)</dt>', page.partition('</header>')[0])
    assert labels == [label, 'Letter to the students']

def test_counts_of_the_units(client, admin, units, course_repo):
    """ A section counts in each unit that offers it, but once in the total of its institution. The
    units with sections, and the ones that contain them, are not deleted """
    assert course_repo
    support.add_section(app, unit_ids=[units['ECCI'], units['EIE']])
    support.add_section(app, unit_ids=[units['ECCI']], number=2)
    support.add_section(app, institution_id=units['UCR'], number=3)
    client.login(admin)
    assert support.cells(client.get('/institutions'), 'stat sections') == ['3', '0']
    page = client.get(f'/institutions/{units["UCR"]}')
    # UCR, FC, EF, FI, ECCI, and EIE
    assert support.cells(page, 'section_count') == ['3', '0', '0', '0', '2', '1']
    for unit in ('EIE', 'FI', 'UCR'):
        client.post(f'/admin/units/{units[unit]}/delete')
        assert 'was not deleted' in client.flashes()[-1][1]
    client.post(f'/admin/units/{units["FC"]}/delete')
    assert 'was not deleted' not in client.flashes()[-1][1]

def test_deleted_section(units, course_repo):
    """ A deleted section takes its rows of units with it, not the units """
    assert course_repo
    section_id = support.add_section(app, unit_ids=[units['ECCI'], units['EIE']])
    assert positions() == [(units['ECCI'], 0), (units['EIE'], 1)]
    with app.app_context():
        db.session.delete(db.session.get(CourseSection, section_id))
        db.session.commit()
        assert AcademicUnit.find(units['ECCI'])
    assert positions() == []
