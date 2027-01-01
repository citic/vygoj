""" The letters to the students of the sections (#262, src/syllabi/): the page with the outline of
the course, the people, the texts that the professors write, the assessment, and the schedule, who
opens it, the form of those texts, which who coordinates the course writes for all the sections,
where they start from, and what happens to them when a section joins its team. See "Letters to the
students" in design/readme.adoc """
import datetime
import html
import re

import pytest

import conftest
import support
from test_material_dates import DATES, commit_dates
from test_pages import check_page
from courses.assessment_scheme import AssessmentComponent, AssessmentScheme
from courses.course_section import CourseSection, Enrollment
from courses.offered_section import OfficeHours
from courses.section_assistant import SectionAssistant
from courses.section_repository import join_team
from db import db
from degrees.degree import StudyPlan
from degrees.plan_emphasis import PlanEmphasis
from offers.offered_course import new_section
from offers.plan_offer import PlanOffer
from syllabi.section_syllabus import SectionSyllabus
from units.institution_calendar import LessonBreak

app = conftest.app
YEAR = support.NEXT_YEAR
# The ids of the institution and the school of support.add_school()
SCHOOL = 2

@pytest.fixture(name='people')
def fixture_people(make_user) -> dict:
    """ The school of support.add_school(), which dean heads, whose published offer 1, in the term I
    of YEAR, has the sections 1, of ann, and 2, of bob, of CI-0112, already configured and without a
    repo. Sam is a student of the section 1, which amy assists, and eve, of the study plan """
    people = { name: make_user(name, fullname=f'{name.title()} Mora',
        email=f'{name}@example.com', roles=('professor',))
        for name in ('dean', 'ann', 'bob', 'kim') }
    people.update({ name: make_user(name, fullname=f'{name.title()} Mora',
        email=f'{name}@example.com') for name in ('sam', 'amy', 'eve', 'joe') })
    support.add_school(app)
    support.set_head(app, SCHOOL, people['dean'])
    support.add_offer(app, 1, year=YEAR, start_date=datetime.date(YEAR, 3, 8), weeks=16)
    for number, name in ((1, 'ann'), (2, 'bob')):
        support.add_offered_section(app, 1, 'CI-0112', [people[name]], 'Mon 9-11', number=number,
            room='Aula 203', configured=True)
    support.enroll(app, people['sam'], 1)
    support.add_plan_student(app, 1, 'B10001', 'Eve Mora', user=people['eve'])
    with app.app_context():
        db.session.add(SectionAssistant(section_id=1, user_id=people['amy'].id, number=1,
            course_title='Programación I', place='ECCI', professor_names='Ann Mora'))
        db.session.commit()
    return people

def save(client, section_id: int = 1, methodology: str = 'We *solve* problems.',
        references: str = ''):
    """ Send the form of the letter of the section, and return the answer """
    return client.post(f'/section/{section_id}/syllabus', data={ 'methodology': methodology,
        'references': references })

def stored() -> list:
    """ Return the texts of the letters of the sections, None without one, by their ids """
    with app.app_context():
        return [section.syllabus and section.syllabus.texts() for section in
            db.session.scalars(db.select(CourseSection).order_by(CourseSection.id))]

def letter(client, user, section_id: int = 1) -> str:
    """ Return the text of the letter that the user opens, without tags, in a line """
    client.login(user)
    response = check_page(client, f'/section/{section_id}/syllabus')
    text = re.search(r'<article.*?</article>', response.text, re.DOTALL)[0]
    return ' '.join(html.unescape(re.sub('<[^>]*>', ' ', text)).split())

def tab(client, section_id: int = 1) -> str:
    """ Return the HTML of the Letter tab of the page of the section, without entities """
    page = html.unescape(client.get(f'/section/{section_id}').text)
    return re.search('<section [^>]*id="?letter"?.*?</section>', page, re.DOTALL)[0]

# Page ---------------------------------------------------------------------------------------------

def test_letter(client, people):
    """ The letter joins what the study plan, the outline, the offer, and the professors tell """
    support.add_outline(app, 'CI-0112', (YEAR, 'I'))
    support.add_team(app, 'CI-0112', people['kim'])
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        link, = section.professor_links
        link.office_place = 'Oficina 4'
        link.office_hours = [OfficeHours(day=2, start_time=datetime.time(9),
            end_time=datetime.time(11))]
        section.syllabus = SectionSyllabus(methodology='Clases *invertidas*.\n\nY <b>más</b>.')
        db.session.commit()
    text = letter(client, people['sam'])
    for part in ('Universidad de Costa Rica', 'Escuela de Computación', 'CI-0112 Programación I',
            f'Section 001 · {YEAR}-I', 'Credits 4', 'Schedule Mon 9:00-11:00', 'Room Aula 203',
            'Virtuality In person', f'Dates From {YEAR}-03-08', '4.5 per week',
            'Professor Ann Mora ann@example.com Tue 9:00-11:00 · Oficina 4',
            'Assistant Amy Mora amy@example.com',
            'Coordinator of the course Kim Mora kim@example.com', 'A course of objects.',
            'Programar con objetos', 'Reutilizar código', 'Clases invertidas . Y más.',
            'Autora. Un libro . 2020'):
        assert part in text, part
    assert 'Bob' not in text

def test_outline_of_the_term(client, people):
    """ The outline is the one in force in the term of the section, and without one the letter only
    has what is not in it """
    support.add_outline(app, 'CI-0112', (YEAR, 'II'), general_objective='Later')
    text = letter(client, people['sam'])
    assert 'Later' not in text and 'General objective' not in text and 'Credits 4' in text
    support.add_outline(app, 'CI-0112', (YEAR - 1, 'I'), general_objective='Now')
    text = letter(client, people['sam'])
    assert 'Later' not in text and 'General objective Now' in text

def test_coordinators_of_the_plan(client, people):
    """ The letter has who coordinates the emphases of the course, or else the common courses """
    for name, codes in (('Software', ['CI-0112']), ('Ciencias', ['CI-0112']), ('Redes', [])):
        support.add_emphasis(app, 1, name, codes)
    with app.app_context():
        StudyPlan.find(1).coordinator_id = people['bob'].id
        PlanEmphasis.find(1).coordinator_id = people['kim'].id
        PlanEmphasis.find(3).coordinator_id = people['dean'].id
        db.session.commit()
    text = letter(client, people['sam'])
    assert 'Coordinator of the emphasis Software Kim Mora kim@example.com' in text
    assert 'common courses' not in text and 'Redes' not in text and 'Ciencias' not in text
    with app.app_context():
        StudyPlan.find(1).courses[0].emphases = []
        db.session.commit()
    text = letter(client, people['sam'])
    assert 'Coordinator of the common courses Bob Mora' in text and 'emphasis' not in text

def test_assessment(client, people):
    """ Each component tells what it weighs in the grade of the course, also the ones of a
    breakdown, and how many of its tasks count """
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        labs = AssessmentScheme(nested=True, owner_section=section)
        labs.components = [AssessmentComponent(position=position, kind='tasks', name=name,
            task_count=1, weight=weight) for position, (name, weight)
            in enumerate((('Design', 25), ('Code', 75)))]
        section.assessment_scheme.components += [
            AssessmentComponent(position=2, kind='tasks', name='Quizzes', task_count=14,
                counted=12, weight=70, description='Every week'),
            AssessmentComponent(position=3, kind='scheme', name='Labs', breakdown=labs, weight=30)]
        db.session.commit()
    assert ('1 Quizzes Every week The best 12 of its 14 tasks count. 70% 2 Labs 30% 2.1 Design Its'
        ' task counts. 7.5% 2.2 Code Its task counts. 22.5%') in letter(client, people['sam'])

# Schedule -----------------------------------------------------------------------------------------

# The section of the repo of the professor in a term with Holy Week, which its calendar skips
TERM = { 'year': 2027, 'term': 'I', 'start_date': datetime.date(2027, 3, 8),
    'end_date': datetime.date(2027, 4, 17) }

def schedule(client, user, section_id: int) -> list:
    """ Return the texts of the cells of each week of the schedule of the letter, or none """
    client.login(user)
    page = client.get(f'/section/{section_id}/syllabus').text
    part = re.search(r'<section [^>]*class="?schedule\b.*?</section>', page, re.DOTALL)
    return [[' '.join(html.unescape(re.sub('<[^>]*>', ' ', cell)).split())
        for cell in re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', row, re.DOTALL)]
        for row in re.findall('<tr.*?</tr>', part[0], re.DOTALL)[1:]] if part else []

def test_schedule(client, professor, student, course_repo):
    """ The schedule has every week of the section, numbered without the ones that its calendar
    skips, the days without lessons, what opens, and the assessments that close, where a section of
    the contents stands for what is inside it with the same date """
    commit_dates(course_repo, DATES)
    unit_id = support.add_unit(app, 'Universidad', skips_holy_week=True)
    section_id = support.add_section(app, institution_id=unit_id, **TERM)
    support.enroll(app, student, section_id)
    with app.app_context():
        db.session.add(LessonBreak(institution_id=unit_id, name='Juan Santamaría',
            first_day=datetime.date(2027, 4, 12), last_day=datetime.date(2027, 4, 12)))
        db.session.commit()
    weeks = schedule(client, student, section_id)
    assert [week[:2] for week in weeks] == [['1', 'Mar 7 – Mar 13'], ['2', 'Mar 14 – Mar 20'],
        ['', 'Mar 21 – Mar 27 No lessons: Holy Week'], ['3', 'Mar 28 – Apr 3'],
        ['4', 'Apr 4 – Apr 10'], ['5', 'Apr 11 – Apr 17 No lessons: Juan Santamaría']]
    assert [week[2] for week in weeks if week[2]] == ['1 Introduction']
    assert weeks[3][2] == '1 Introduction'
    assert weeks[4][3] == 'Wed, Apr 7: 1.2 Echo Sat, Apr 10: 1 Introduction'
    assert schedule(client, professor, section_id) == weeks

def test_schedule_without_dates(client, student, course_repo):
    """ Contents that are always open make no schedule, and neither do the drafts """
    assert course_repo
    section_id = support.add_section(app, **TERM)
    support.enroll(app, student, section_id)
    assert schedule(client, student, section_id) == []

# Readers ------------------------------------------------------------------------------------------

def test_readers(client, people, admin):
    """ The ones who have something to do with the section open its letter, with every email, and
    who may enroll in it, without the one of the assistant. For the others it does not exist """
    support.add_team(app, 'CI-0112', people['kim'])
    for user in (people['sam'], people['ann'], people['kim'], people['dean'], admin):
        assert 'Amy Mora amy@example.com' in letter(client, user), user.username
    text = letter(client, people['eve'])
    assert 'Amy Mora' in text and 'amy@' not in text and 'ann@example.com' in text
    for user in (people['joe'], people['amy'], people['bob']):
        client.login(user)
        assert client.get('/section/1/syllabus').status_code == 404, user.username
    assert client.get('/section/99/syllabus').status_code == 404

def test_visitors(client, people):
    """ Visitors log in first, whatever the section """
    assert people
    for section_id in (1, 99):
        response = client.get(f'/section/{section_id}/syllabus')
        assert response.status_code == 302 and '/user?next=' in response.headers['Location']

@pytest.mark.parametrize('change', [
    lambda section: setattr(section, 'configured', False),
    lambda section: setattr(section, 'end_date', datetime.date(2020, 1, 1)),
    lambda section: section.offer.publish(False)])
def test_sections_that_are_not_open(client, people, change):
    """ Who is not in the section reads its letter only while they may enroll in it """
    client.login(people['eve'])
    assert client.get('/section/1/syllabus').status_code == 200
    with app.app_context():
        change(db.session.get(CourseSection, 1))
        db.session.commit()
    assert client.get('/section/1/syllabus').status_code == 404

def test_student_who_withdrew(client, people):
    """ A student who left the section, which is not in their plan, does not read its letter """
    with app.app_context():
        enrollment = Enrollment.find(db.session.get(CourseSection, 1), people['sam'].id)
        enrollment.withdrawn_at = datetime.datetime.now(datetime.timezone.utc)
        db.session.commit()
    client.login(people['sam'])
    assert client.get('/section/1/syllabus').status_code == 404

def test_links(client, people):
    """ The offer of the unit, the home page, and the page of the section link the letters that the
    user opens, and no others """
    url = re.compile(r'/section/(\d+)/syllabus')
    def linked(path: str) -> set:
        return set(url.findall(client.get(path).text))
    offer = f'/unit/{SCHOOL}?offer=1'
    assert linked(offer) == set()
    for name, found in (('sam', {'1'}), ('eve', {'1', '2'}), ('joe', set()), ('ann', {'1'}),
            ('dean', {'1', '2'})):
        client.login(people[name])
        assert linked(offer) == found, name
    client.login(people['eve'])
    assert linked('/') == {'1', '2'}
    client.login(people['sam'])
    assert linked('/course/CI0112') == {'1'}
    client.login(people['ann'])
    assert linked('/section/1') == {'1'}

# Form ---------------------------------------------------------------------------------------------

def test_save(client, people, log_events):
    """ The professor writes the methodology and the references, a line each. The ones of the
    outline are not copied, so the letter follows it """
    support.add_outline(app, 'CI-0112', (YEAR - 1, 'I'), references=['First', 'Second  one'])
    client.login(people['ann'])
    assert 'First\nSecond one</textarea>' in tab(client)
    response = save(client, references='First\r\n\r\n Second  one \r\n')
    assert response.headers['Location'] == '/section/1#letter'
    assert stored() == [('We *solve* problems.', None), None]
    save(client, references='Second one\n_Third_')
    save(client, references='Second one\n_Third_')
    assert stored()[0] == ('We *solve* problems.', ['Second one', '_Third_'])
    assert [event['data'] for event in log_events('section_syllabus')] == [
        { 'section_id': 1, 'own_references': False }, { 'section_id': 1, 'own_references': True }]
    text = letter(client, people['sam'])
    assert 'We solve problems.' in text and 'Second one Third' in text and 'First' not in text

@pytest.mark.parametrize('fields, error', [
    ({ 'methodology': 'x' * 20_001 }, '20000'), ({ 'references': 'y\n' * 101 }, '100 references'),
    ({ 'references': 'y' * 1001 }, 'up to 1000 characters')])
def test_errors(client, people, fields, error):
    """ The page shows the texts again with their errors, in the Letter tab, and stores nothing """
    client.login(people['ann'])
    response = save(client, **fields)
    assert response.status_code == 200 and error in html.unescape(response.text)
    assert re.search('id="?letter_tab"?[^>]*aria-selected="?true', response.text)
    assert stored() == [None, None]

def test_what_the_letter_lacks(client, people):
    """ Who writes the letter knows what it lacks, until nothing is missing """
    client.login(people['ann'])
    page = tab(client)
    for text in ('no published outline', 'methodology is not written', 'no bibliographic',
            'office hours in Settings: Ann Mora', 'assessment weighs nothing', 'no schedule'):
        assert text in page, text
    save(client, references='One')
    page = tab(client)
    assert 'methodology is not written' not in page and 'no bibliographic' not in page

def test_suggestion(client, people):
    """ The next section of a professor starts with their last letter of the course, which its
    students do not see until the professor saves it """
    client.login(people['ann'])
    save(client, references='Mine')
    assert 'These texts are the ones' not in tab(client)
    with app.app_context():
        db.session.get(CourseSection, 2).professor_ids = [people['ann'].id]
        db.session.commit()
    page = tab(client, 2)
    assert 'wrote for section 001' in page and 'We *solve* problems.</textarea>' in page
    assert 'Mine</textarea>' in page and stored()[1] is None
    assert 'solve' not in letter(client, people['eve'], 2)
    # Others start with nothing
    client.login(people['bob'])
    with app.app_context():
        db.session.get(CourseSection, 2).professor_ids = [people['bob'].id]
        db.session.commit()
    assert 'We *solve*' not in tab(client, 2)

# Teams --------------------------------------------------------------------------------------------

def test_coordinated_course(client, people, log_events):
    """ Who coordinates the course writes the letters of all its sections at once, and their
    professors only read them """
    client.login(people['ann'])
    save(client, methodology='Mine')
    support.add_team(app, 'CI-0112', people['kim'])
    page = tab(client)
    assert 'readonly' in page and 'Kim Mora coordinates' in page and 'Save</button>' not in page
    assert save(client, methodology='Mine again').status_code == 403
    client.login(people['kim'])
    page = tab(client)
    assert 'readonly' not in page and 'sections, 001, 002' in page
    assert save(client, 2, 'Ours').headers['Location'] == '/section/2#letter'
    assert stored() == [('Ours', None), ('Ours', None)]
    assert [event['data']['team_code'] for event in log_events('section_syllabus')[1:]] \
        == [f'UCR-CI0112-{YEAR}a'] * 2

def test_who_writes(client, people, admin):
    """ Only the professors of the section, or who coordinates its course, write its letter """
    for user in (people['sam'], people['bob'], people['dean'], people['amy'], admin):
        client.login(user)
        assert save(client).status_code == 403, user.username
    assert stored() == [None, None]

def test_new_section_of_the_team(client, people):
    """ A section that the unit adds to a coordinated course takes the letter of the others """
    support.add_team(app, 'CI-0112', people['kim'])
    client.login(people['kim'])
    save(client, methodology='Ours')
    with app.test_request_context():
        offer = PlanOffer.find(1)
        section = new_section(offer, db.session.get(CourseSection, 1).offered_course_id)
        section.number = 3
        join_team(section)
        db.session.add(section)
        db.session.commit()
    assert stored()[2] == ('Ours', None)

def test_deleted_author(client, people):
    """ The letter stays when the account of who wrote it is deleted """
    client.login(people['ann'])
    save(client)
    with app.app_context():
        section = db.session.get(CourseSection, 1)
        section.professor_ids = [people['bob'].id]
        db.session.commit()
        db.session.execute(db.text('DELETE FROM users WHERE id = :id'), { 'id': people['ann'].id })
        db.session.commit()
        assert db.session.get(SectionSyllabus, 1).author_id is None
    assert stored()[0] == ('We *solve* problems.', None)
