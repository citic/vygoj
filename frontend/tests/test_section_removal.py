""" The deletion and the archive of the sections (#97): which work of the students a deletion would
lose, what it deletes, and who may do it, also who heads the units of the section. See "Closing a
section" in design/readme.adoc """
import datetime
import re

import pytest

import conftest
import support
from test_repeated_courses import day, enroll, enrolled_sections, make_section
from test_user_activity import add_activity, stored
from activity_log import log_event, log_folder, read_events
from courses import grade_history
from courses.assessment_scheme import AssessmentScheme
from courses.concept_assessment import ConceptAssessment
from courses.course_section import CourseSection, Enrollment, current_section
from courses.grade_history import GradeHistory
from courses.repo_course import now
from courses.section_calendar import today
from courses.section_invitation import SectionInvitation
from courses.section_work import own_workers
from daily_activity import DailyActivity, rebuild
from db import db
from runs import Run
from users import Progress

app = conftest.app
COURSE = support.SAMPLE_COURSE
OPEN_CODE, TERM_CODE = support.OPEN_CODE, support.TERM_CODE
WORK_KINDS = ('runs', 'saves', 'answers')

@pytest.fixture(name='section_id')
def fixture_section_id(course_repo) -> int:
    """ The section of the term, of code TERM_CODE """
    assert course_repo
    return support.add_section(app, **support.TERM_SECTION)

def add_grade(user, code: str = TERM_CODE, grade: float = 80):
    """ Store the grade of the user in a problem in the section of the code """
    with app.app_context():
        db.session.add(Progress(user_id=user.id, course=COURSE, section_code=code,
            evaluation='sum', grade=grade))
        db.session.commit()

def workers(section_id: int) -> set:
    """ Return the ids of the users with work of their own in the section """
    with app.app_context():
        return own_workers(CourseSection.find(section_id))

def section(section_id: int) -> CourseSection | None:
    """ Return the section, or None if it was deleted """
    with app.app_context():
        return CourseSection.find(section_id)

def texts(response) -> str:
    """ Return the text of the main element of the page, in a line """
    main = re.search(r'<main.*</main>', response.text, re.DOTALL)[0]
    return ' '.join(re.sub(r'<[^>]*>', ' ', main).split())

def disabled(response) -> dict:
    """ Return whether the button of each form of the page is disabled, as {class: bool} """
    return { name: 'disabled' in button for name, button in re.findall(
        r'<form[^>]*class="?(archive|delete)"?[^>]*>.*?<button([^>]*)>', response.text,
        re.DOTALL) }

# Work ---------------------------------------------------------------------------------------------

def test_visits_are_not_work(student, professor, section_id):
    """ Who only opened the course did no work, nor the professor who ran the solution of a
    student, but a run, a saved solution, or an answer is work """
    support.enroll(app, student, section_id)
    add_activity(student, 1, visits=9)
    add_activity(professor, 1, runs=2)
    assert not workers(section_id)
    for days_before, kind in enumerate(WORK_KINDS, 2):
        add_activity(student, days_before, **{ kind: 1 })
        assert workers(section_id) == { student.id }
        with app.app_context():
            db.session.execute(db.delete(DailyActivity).where(getattr(DailyActivity, kind) == 1,
                DailyActivity.user_id == student.id))
            db.session.commit()
    assert not workers(section_id)

def test_work_in_both_sections(student, both_sections):
    """ What counts in both sections is in the other one, so neither has it on its own, until one of
    them is the only one that has it """
    open_id, term_id = both_sections
    add_activity(student, 3, TERM_CODE, runs=2, saves=1)
    add_activity(student, 3, OPEN_CODE, shared=True, runs=2, saves=1)
    add_grade(student, TERM_CODE)
    add_grade(student, OPEN_CODE)
    assert not workers(open_id) and not workers(term_id)
    # A run that the other section does not take, e.g. of a problem that it does not have
    add_activity(student, 2, OPEN_CODE, runs=1)
    assert workers(open_id) == { student.id } and not workers(term_id)

@pytest.mark.parametrize('own, other', [({ 'runs': 2 }, { 'runs': 1 }),
    ({ 'saves': 1 }, { 'runs': 5 }), ({ 'answers': 1 }, {})])
def test_part_of_the_work_in_the_other_section(student, both_sections, own, other):
    """ The work of a day is of the section if the other one has less of any kind """
    add_activity(student, 3, TERM_CODE, **own)
    if other:
        add_activity(student, 3, OPEN_CODE, shared=True, **other)
    assert workers(both_sections[1]) == { student.id }

def test_work_in_three_sections(student, both_sections):
    """ With work in more than two sections in a day, nobody knows which one has what """
    add_activity(student, 3, TERM_CODE, runs=1)
    add_activity(student, 3, OPEN_CODE, shared=True, runs=1)
    assert not workers(both_sections[1])
    add_activity(student, 3, '2026a00002', runs=1)
    assert workers(both_sections[1]) == { student.id }

def test_work_without_activity(student, section_id):
    """ A grade without activity, which could not be counted, is work, and so is what the professor
    assessed, though the student did nothing """
    add_activity(student, 1, visits=1)
    add_grade(student)
    assert workers(section_id) == { student.id }
    with app.app_context():
        db.session.execute(db.delete(Progress))
        db.session.add(ConceptAssessment(user_id=student.id, course=COURSE,
            section_code=TERM_CODE, concept_code='loop', created=now(), updated=now()))
        db.session.commit()
    assert workers(section_id) == { student.id }

# Deleting -----------------------------------------------------------------------------------------

@pytest.fixture(name='enrolled_id')
def fixture_enrolled_id(student, section_id) -> int:
    """ The section of the term, where a student only opened the course, and another one is
    invited """
    support.enroll(app, student, section_id)
    add_activity(student, 1, visits=3)
    with app.app_context():
        db.session.add(SectionInvitation(section_id=section_id, email='new@example.com'))
        db.session.commit()
    return section_id

def test_professors_only_archive(client, professor, enrolled_id):
    """ Which sections exist is of the units, so a professor only archives theirs, also the ones
    where nobody worked, whatever the request """
    client.login(professor)
    url = f'/section/{enrolled_id}/delete'
    assert url in support.course_lists(client.get('/'))['taught_courses']
    page = client.get(url)
    assert 'Archive section 001 of CI0112' in texts(page)
    assert 'Test Institute offers this section, so only who manages the unit deletes it' \
        in texts(page)
    assert disabled(page) == { 'archive': False }
    assert client.post(url).status_code == 403 and section(enrolled_id)

def test_delete_an_empty_section(client, admin, enrolled_id, course_repo, log_events):
    """ An administrator deletes a section where nobody worked, after a page that tells what is
    lost, with its enrollments, invitations, and assessment scheme, and its commit is released """
    section_id, commit = enrolled_id, course_repo.head()
    course_repo.commit({ 'new.txt': 'text' })
    client.login(admin)
    page = client.get(f'/section/{section_id}/delete')
    text = texts(page)
    assert 'Nobody has worked in this section' in text
    assert '1 enrolled student, who has done nothing here' in text
    assert '1 pending invitation will be lost' in text
    assert disabled(page) == { 'archive': False, 'delete': False }
    assert section(section_id) and course_repo.section_commits() == [commit]
    response = client.post(f'/section/{section_id}/delete')
    assert response.location.endswith('/#taught_courses')
    assert ('success', 'Section 001 of CI0112 deleted.') in client.flashes()
    assert section(section_id) is None and not course_repo.section_commits()
    for model in (Enrollment, SectionInvitation, AssessmentScheme):
        assert support.count(app, model) == 0
    [event] = log_events('section_delete')
    assert event['section_code'] == TERM_CODE and event['data']['section_id'] == section_id
    assert (event['data']['students'], event['data']['invitations']) == (1, 1)
    assert event['data']['commit'] == commit
    assert client.get(f'/section/{section_id}/delete').status_code == 404
    assert client.post(f'/section/{section_id}/delete').status_code == 404

def test_schemes_with_a_name(client, admin, section_id):
    """ The scheme with a name of the section stays while another section uses it. Its page tells
    the ones that nobody uses, which are deleted with it """
    other_id = support.add_section(app, **{ **support.TERM_SECTION, 'number': 2 })
    with app.app_context():
        scheme = CourseSection.find(section_id).assessment_scheme
        scheme.name = 'Shared scheme'
        CourseSection.find(other_id).assessment_scheme = scheme
        db.session.add(AssessmentScheme(name='Forgotten scheme', owner_section_id=section_id))
        db.session.commit()
    client.login(admin)
    page = client.get(f'/section/{section_id}/delete').text
    assert 'will be deleted too: Forgotten scheme.' in page and 'Shared scheme' not in page
    client.post(f'/section/{section_id}/delete')
    def schemes() -> set:
        with app.app_context():
            return { (scheme.name, scheme.owner_section_id)
                for scheme in db.session.scalars(db.select(AssessmentScheme)) if scheme.name }
    assert schemes() == { ('Shared scheme', None) }
    client.post(f'/section/{other_id}/delete')
    assert schemes() == set()

def test_delete_the_copy_of_the_work(client, admin, student, both_sections):
    """ A section whose work is all in the other one is deleted with its grades, and what the
    student did still counts in their totals. Then the other section has that work on its own, and
    a new section with the same code starts without it """
    open_id, term_id = both_sections
    add_activity(student, 3, TERM_CODE, visits=1, runs=2)
    add_activity(student, 3, OPEN_CODE, shared=True, runs=2)
    add_activity(student, 3, '', '', visits=4)
    moment = now()
    for code in (OPEN_CODE, TERM_CODE):
        add_grade(student, code)
        with app.app_context():
            db.session.add(GradeHistory(user_id=student.id, course=COURSE, section_code=code,
                evaluation='sum', day=today(), grade=80))
            db.session.add(Run(user_id=student.id, course=COURSE, section_code=code,
                problem='sum', code_hash='x', started=moment, finished=moment))
            db.session.commit()
    client.login(admin)
    client.post(f'/section/{term_id}/delete')
    assert section(term_id) is None
    with app.app_context():
        for model in (Progress, GradeHistory, Run):
            assert db.session.scalars(db.select(model.section_code)).all() == [OPEN_CODE]
    assert [row[2:] for row in stored()] == [('', '', False, { 'visits': 5, 'runs': 2 }),
        (COURSE, OPEN_CODE, True, { 'runs': 2 })]
    assert workers(open_id) == { student.id }
    assert not workers(support.add_section(app, **support.TERM_SECTION))

def test_section_with_work_is_not_deleted(client, professor, student, admin, make_user, section_id): # pylint: disable=too-many-arguments,too-many-positional-arguments
    """ A section with work shows its professor the progress of each student, also of the ones who
    withdrew, and nobody deletes it, whatever the request """
    left = make_user('bob')
    for user in (student, left):
        support.enroll(app, user, section_id)
        add_activity(user, 2, runs=1)
        add_grade(user)
    client.login(professor)
    client.post(f'/section/{section_id}/student/{left.id}/withdraw')
    page = client.get(f'/section/{section_id}/delete')
    assert '2 students have work in this section' in texts(page)
    assert disabled(page) == { 'archive': False }
    assert support.cells(page, 'status') == ['Enrolled', 'Withdrawn']
    assert support.cells(page, 'solved') == ['1', '1']
    assert support.cells(page, 'last_active') == ['2 days ago'] * 2
    assert all(grade.endswith('%') and grade != '0%' for grade in support.cells(page, 'grade'))
    assert f'/section/{section_id}/student/{student.id}' in page.text
    assert f'/section/{section_id}/student/{left.id}' not in page.text
    client.login(admin)
    page = client.get(f'/section/{section_id}/delete')
    assert disabled(page) == { 'archive': False, 'delete': True }
    assert not support.cells(page, 'status')
    response = client.post(f'/section/{section_id}/delete')
    assert response.location.endswith(f'/section/{section_id}/delete')
    assert any('was not deleted, because its students have work' in message
        for _, message in client.flashes())
    assert section(section_id) and support.count(app, Progress) == 2

def test_only_the_professor_of_the_section(client, professor, student, make_user, section_id):
    """ Neither other professors, nor students, nor visitors delete or archive a section, and the
    requests need the token of the page """
    urls = [f'/section/{section_id}/{action}' for action in ('delete', 'archive')]
    for user in (None, student, make_user('other', roles=['professor'])):
        if user:
            client.login(user)
            assert client.get(urls[0]).status_code == 403
        assert all(client.post(url).status_code in (403, 404) for url in urls)
    client.login(professor)
    for url in urls:
        client.post(url, csrf=False)
    assert section(section_id) and section(section_id).archive_date is None
    assert client.get('/section/999999/delete').status_code == 404

# Archiving ----------------------------------------------------------------------------------------

def test_archive(client, professor, student, section_id, log_events):
    """ An archived section keeps its dates and the work of its students, who only read it, and its
    professor saves its form and opens it again """
    support.enroll(app, student, section_id)
    add_grade(student)
    client.login(professor)
    end_date = section(section_id).end_date
    response = client.post(f'/section/{section_id}/archive')
    assert response.location.endswith('/#taught_courses')
    stored_section = section(section_id)
    with app.app_context():
        assert stored_section.is_archived() and stored_section.has_ended()
        assert (stored_section.archive_date, stored_section.end_date) == (today(), end_date)
        archive_date = today().isoformat()
    [event] = log_events('section_edit')
    assert event['data']['changes'] == { 'archive_date': [None, archive_date] }
    page = client.get(f'/section/{section_id}/delete')
    assert disabled(page) == { 'archive': True }
    client.post(f'/section/{section_id}/archive')
    assert any('was already archived' in message for _, message in client.flashes())
    assert len(log_events('section_edit')) == 1

def test_form_of_a_section_archived_early(client, professor, section_id):
    """ The form keeps an archive date before the end only if the section has it already """
    fields = { 'duration': 'semester', 'weeks': 16,
        'start_date': support.TERM_SECTION['start_date'].isoformat(),
        'end_date': support.TERM_SECTION['end_date'].isoformat(), 'modality': 'regular',
        'self_enroll': 'y', 'cost': '0', 'currency': 'USD' }
    client.login(professor)
    client.post(f'/section/{section_id}/archive')
    url = f'/section/{section_id}'
    archive_date = section(section_id).archive_date
    assert client.post(url, data={ **fields, 'modality': 'tutoring',
        'archive_date': archive_date.isoformat() }).status_code == 302
    assert section(section_id).modality == 'tutoring'
    response = client.post(url, data={ **fields,
        'archive_date': (archive_date + datetime.timedelta(days=1)).isoformat() })
    assert 'The archive date must not be before the start and end dates.' in response.text
    assert client.post(url, data={ **fields, 'archive_date': '' }).status_code == 302
    assert section(section_id).archive_date is None

@pytest.mark.parametrize('start, end, archive, last_day', [(-30, 90, None, 90), (-30, 90, 120, 90),
    (-30, 90, 0, -1), (-30, None, 0, -1), (-30, None, None, None), (30, 90, 0, -1)])
def test_last_day(start, end, archive, last_day):
    """ The lessons of a section end in its end date, or the day before it is archived """
    with app.app_context():
        early = make_section(start, end)
        early.archive_date = None if archive is None else day(archive)
        assert early.last_day() == (None if last_day is None else day(last_day))
        assert early.has_ended() == (last_day is not None and last_day < 0)
        assert early.excludes(early)

def test_students_of_an_archived_section_go_on_in_another_one(client, student, professor,
        section_id):
    """ The students of a section that was archived early, e.g. because its professor left, enroll
    in another one of the same dates, and see it, whichever was offered first """
    support.enroll(app, student, section_id)
    other_id = support.add_section(app, self_enroll=True,
        **{ **support.TERM_SECTION, 'number': 2 })
    client.login(student)
    enroll(client, other_id)
    assert enrolled_sections(student) == [section_id]
    client.login(professor)
    client.post(f'/section/{section_id}/archive')
    client.login(student)
    enroll(client, other_id)
    assert enrolled_sections(student) == [section_id, other_id]
    with app.app_context():
        sections = [CourseSection.find(key) for key in (section_id, other_id)]
        assert current_section(sections).id == other_id
        # Also when the archived one was offered later, or started later
        sections[0].id, sections[0].start_date = 999, day(-20)
        assert current_section(sections).id == other_id
        db.session.rollback()

# Heads of units -----------------------------------------------------------------------------------

@pytest.fixture(name='dean')
def fixture_dean(make_user) -> support.TestUser:
    """ Who heads the faculty """
    return make_user('dean', fullname='Dean Mora')

@pytest.fixture(name='offered')
def fixture_offered(course_repo, dean) -> dict:
    """ The ids of a section that a school offers, and of its units: an institution (ucr) with two
    faculties, the one of the dean (fi), with the school (ecci), and another one (fc) """
    assert course_repo
    ucr = support.add_unit(app, 'Universidad de Costa Rica', acronym='UCR')
    faculty = support.add_unit(app, 'Ingeniería', ucr, head=dean, acronym='FI')
    school = support.add_unit(app, 'Computación', faculty, acronym='ECCI')
    other = support.add_unit(app, 'Ciencias', ucr, acronym='FC')
    return { 'section': support.add_section(app, **support.TERM_SECTION, unit_ids=[school]),
        'ucr': ucr, 'fi': faculty, 'ecci': school, 'fc': other }

def test_sections_of_a_unit(client, dean, offered):
    """ Who heads a faculty sees the sections that its schools offer, and only the ones of the units
    inside theirs """
    support.add_section(app, number=7, year=2025, term='III')
    client.login(dean)
    page = client.get(f'/institutions/{offered["ucr"]}').text
    assert re.findall(r'/admin/units/(\d+)/sections', page) == [str(offered['ecci'])]
    page = client.get(f'/admin/units/{offered["ecci"]}/sections')
    assert support.cells(page, 'number') == ['001'] and support.cells(page, 'period') == ['2026-I']
    assert support.cells(page, 'professor') == ['Prof'] and support.cells(page, 'students') == ['0']
    assert f'/section/{offered["section"]}/delete?unit={offered["ecci"]}' in page.text
    for query, found in (('ci0112', 1), ('2026-I', 1), ('number:001', 1), ('professor:xyz', 0)):
        page = client.get(f'/admin/units/{offered["ecci"]}/sections?q={query}')
        assert len(support.cells(page, 'number')) == found
    # The faculty offers none by itself
    assert not support.cells(client.get(f'/admin/units/{offered["fi"]}/sections'), 'number')
    for unit in ('ucr', 'fc'):
        assert client.get(f'/admin/units/{offered[unit]}/sections').status_code == 403
    assert client.get('/admin/units/999999/sections').status_code == 404

def test_head_sees_only_totals(client, dean, student, offered):
    """ Who heads a unit archives its sections, but sees neither who the students are nor their
    grades, and does not delete their work """
    support.enroll(app, student, offered['section'])
    add_activity(student, 2, runs=1)
    add_grade(student)
    client.login(dean)
    url = f'/section/{offered["section"]}'
    page = client.get(f'{url}/delete?unit={offered["ecci"]}')
    text = texts(page)
    assert 'Enrolled students 1 Students with work 1 Last activity 2 days ago' in text
    assert student.fullname not in text and '%' not in text
    assert f'student/{student.id}' not in page.text
    client.post(f'{url}/delete?unit={offered["ecci"]}')
    assert section(offered['section'])
    response = client.post(f'{url}/archive?unit={offered["ecci"]}')
    assert response.location.endswith(f'/admin/units/{offered["ecci"]}/sections')
    with app.app_context():
        assert CourseSection.find(offered['section']).is_archived()
    # They still do not see the page of the section
    assert client.get(url).status_code == 403

def test_head_deletes_an_empty_section(client, dean, offered, log_events):
    """ Who heads a unit deletes its empty sections, and goes back to the list of the unit, which is
    one of the section, whatever the request says """
    client.login(dean)
    url = f'/section/{offered["section"]}/delete'
    assert '/#taught_courses' in client.get(f'{url}?unit={offered["fc"]}').text
    response = client.post(f'{url}?unit={offered["ecci"]}')
    assert response.location.endswith(f'/admin/units/{offered["ecci"]}/sections')
    assert section(offered['section']) is None
    assert log_events('section_delete')[0]['user'] == 'dean'

def test_other_heads(client, make_user, admin, offered):
    """ Who heads another unit, or headed the one of the section before, closes nothing, but an
    administrator does """
    other = make_user('other')
    support.add_unit(app, 'Física', offered['fc'], head=other)
    urls = [f'/section/{offered["section"]}/{action}' for action in ('archive', 'delete')]
    client.login(other)
    assert client.get(urls[1]).status_code == 403
    assert [client.post(url).status_code for url in urls] == [403, 403]
    client.login(admin)
    assert client.get(urls[1]).status_code == 200
    assert client.post(urls[1]).status_code == 302
    assert section(offered['section']) is None

# The log ------------------------------------------------------------------------------------------

def test_rebuild_after_a_deletion(student):
    """ The activity in a deleted section counts out of any course, and its grades are forgotten,
    but not the ones of a later section with the same code """
    place = { 'course': COURSE, 'section_code': TERM_CODE }
    shared = { 'shared_section_code': OPEN_CODE }
    with app.app_context():
        log_event('visit', user=student.username, **place)
        log_event('run_new', { 'grade': 50, **shared }, user=student.username, material='sum',
            **place)
        log_event('section_delete', user='prof', **place)
        log_event('run_new', { 'grade': 70 }, user=student.username, material='echo', **place)
        events = list(read_events(log_folder()))
        assert rebuild(events) == 3
        assert grade_history.rebuild(events) == 2
        grades = { (row.section_code, row.evaluation): row.grade
            for row in db.session.scalars(db.select(GradeHistory)) }
    assert grades == { (OPEN_CODE, 'sum'): 50, (TERM_CODE, 'echo'): 70 }
    assert [row[2:] for row in stored()] == [('', '', False, { 'visits': 1, 'runs': 1 }),
        (COURSE, OPEN_CODE, True, { 'runs': 1 }), (COURSE, TERM_CODE, False, { 'runs': 1 })]
