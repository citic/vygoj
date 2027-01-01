""" The load of the file with the curriculum of a study plan and the outlines of its courses (#262):
what it changes in the plan, the outlines that it stores without publishing them, from a file or
from a repo, its errors, and who may load it. The content of the outlines is tested in
test_outline_content.py. See "Load of a curriculum" in design/readme.adoc """
import html
import io
import json
import re

import pytest
import yaml

import conftest
import support
from check_repo import VALIDATORS
from config_file import MAX_SIZE, parse
from db import db
from degrees.curriculum import Curriculum
from degrees.degree import MAX_PLANS, StudyPlan
from degrees.plan_course import MAX_PLAN_COURSES, InstitutionCourse, delete_unused_courses
from outlines.course_outline import CourseOutline
from outlines.curriculum_file import CurriculumFile

app = conftest.app

OUTLINE = { 'hours': { 'theory': 3 }, 'description': { 'es': 'Un curso', 'en': 'A course' },
    'general_objective': 'Programar', 'objectives': { 'zeta': 'Reutilizar', 'alfa': 'Probar' },
    'references': ['Un libro'],
    'concept_map': { 'objects': { 'objectives': ['zeta', 'alfa'],
        'concepts': { 'class': 'Clase' } } } }

# The curriculum of the plan 420705 in the list of a repo
PLAN = { 'plan': 420705, 'courses': [{ 'code': 'CI-0112', 'credits': 9 }] }

@pytest.fixture(name='manager')
def fixture_manager(client, admin):
    """ The administrator logged in """
    client.login(admin)
    return client

@pytest.fixture(name='plan_id')
def fixture_plan_id(units) -> int:
    """ The study plan 420705 of ECCI, whose id is 1, with CI-0112 and CI-0113, which ECCI teaches,
    and MA-0291, a service course of EF, and another plan without courses """
    support.add_degree(app, units['ECCI'], plans=[{ 'code': '420705' }, { 'code': '420706' }])
    support.add_service_courses(app, units['EF'], [('MA-0291', 'Cálculo', 4, 1)])
    support.add_plan_courses(app, 1, [('CI-0112', 'Programación I', 4, 1),
        ('CI-0113', 'Programación II', 4, 2), ('MA-0291', 'Cálculo', 4, 1, units['EF'])])
    return 1

def curriculum(*entries, **fields) -> str:
    """ Return the text of a file with the courses for the plan 420705 """
    return yaml.safe_dump({ 'plan': '420705', 'locales': ['es', 'en'], 'courses': list(entries),
        **fields }, allow_unicode=True, sort_keys=False)

def plans(content: dict, *others, **fields) -> str:
    """ Return the text of the list of study plans of a repo, with the given curriculum of the plan
    420705, or its include, after the other plans """
    # YAML is a superset of JSON, which does not write the objects that are twice as aliases
    return json.dumps({ 'plans': [*others, { 'code': '420705', 'curriculum': content,
        **fields }] })

def send(client, text: str | bytes, plan_id: int = 1, **options):
    """ Send the file of the text, and return the page with what it changes """
    content = text.encode() if isinstance(text, str) else text
    return client.post(f'/admin/plans/{plan_id}/load', data={
        'curriculum': (io.BytesIO(content), 'curriculum.yaml') }, **options)

def confirm(client, page, plan_id: int = 1):
    """ Send the form of the page that shows what a file changes """
    form = page.text[page.text.index(f'/admin/plans/{plan_id}/load'):]
    fields = { name: html.unescape(double or single or plain) for name, double, single, plain in
        re.findall(r'type="?hidden"? name="?(\w+)"? value=(?:"([^"]*)"|\'([^\']*)\'|([^\s>]*))',
            form) }
    return client.post(f'/admin/plans/{plan_id}/load', data=fields, follow_redirects=True)

def can_confirm(page) -> bool:
    """ Return whether the page has the button that loads the file """
    return re.search(r'name="?confirm\b', page.text) is not None

def errors(page) -> list:
    """ Return the places and the texts of the errors that the page shows """
    return list(zip(support.cells(page, 'place', 'th'), support.cells(page, 'error')))

def courses(plan_id: int = 1) -> dict:
    """ Return the values of the courses of the plan, by their codes """
    with app.app_context():
        return { item.code: (item.name, item.credits, item.term, item.requisites,
            item.corequisites, [emphasis.name for emphasis in item.emphases])
            for item in Curriculum(db.session.get(StudyPlan, plan_id)).plan_items }

def outlines() -> list:
    """ Return the code, start, and content of each outline """
    with app.app_context():
        return [(outline.course.code, outline.start_year, outline.content)
            for outline in db.session.scalars(db.select(CourseOutline).order_by(CourseOutline.id))]

def publish(code: str, content: dict, year: int):
    """ Publish an outline of the course from the year """
    with app.app_context():
        course_id = db.session.scalar(db.select(InstitutionCourse.id).filter_by(code=code))
        db.session.add(CourseOutline(course_id=course_id, content=content, start_year=year,
            start_term='I'))
        db.session.commit()

@pytest.mark.usefixtures('plan_id')
def test_load(manager, units, log_events):
    """ The user sees what the file changes, and the plan and the outlines change when they confirm
    it. What the file does not tell stays """
    page = send(manager, curriculum({ 'code': 'ci-0113', 'credits': 5, 'term': 'III',
        'requisites': 'ci-0112', **OUTLINE }, { 'code': 'CI-0112' },
        { 'code': 'CI-0120', 'name': 'Arquitectura', 'credits': 4, 'term': 3,
            'emphases': ['Redes'] }, { 'code': 'OPT-', 'name': 'Optativo', 'credits': 3 }))
    assert support.cells(page, 'code', 'th') == ['CI-0113', 'CI-0112', 'CI-0120', 'OPT-']
    changes = support.cells(page, 'plan_changes')
    assert all(text in changes[0] for text in ('Credits: 4 → 5', 'Term II → Term III',
        'Requisites: — → CI-0112')) and 'Name' not in changes[0]
    assert changes[1:] == ['Unchanged', 'New', 'New']
    assert support.cells(page, 'outline_changes') == ['New', '', '', '']
    assert 'New emphases: Redes.' in page.text and 'which stays: MA-0291.' in page.text
    assert courses()['CI-0113'][1] == 4 and not outlines()
    page = confirm(manager, page)
    assert page.request.url.endswith(f'/unit/{units["ECCI"]}?plan=1')
    assert '1 outline is ready to be published.' in page.text
    assert courses() == { 'CI-0112': ('Programación I', 4, 1, '', '', []),
        'MA-0291': ('Cálculo', 4, 1, '', '', []),
        'CI-0113': ('Programación II', 5, 3, 'CI-0112', '', []),
        'CI-0120': ('Arquitectura', 4, 3, '', '', ['Redes']),
        'OPT-': ('Optativo', 3, None, '', '', []) }
    [(code, year, content)] = outlines()
    assert (code, year) == ('CI-0113', None)
    assert content == { 'locales': ['es', 'en'], **OUTLINE }
    # The order of the objectives is the one of the file
    assert list(content['objectives']) == ['zeta', 'alfa']
    assert log_events('study_plan')[-1]['data'] == { 'action': 'load', 'plan_id': 1,
        'source': 'file', 'added': ['CI-0120', 'OPT-'], 'changed': ['CI-0113'],
        'outlines': ['CI-0113'] }

@pytest.mark.usefixtures('plan_id')
def test_load_again(manager):
    """ A file that changes nothing cannot be loaded, and the next outline takes the place of the
    one that is not published, never of the published ones """
    publish('CI-0113', { 'locales': ['es', 'en'], **OUTLINE }, 2020)
    text = curriculum({ 'code': 'CI-0113', **OUTLINE })
    page = send(manager, text)
    assert support.cells(page, 'outline_changes') == ['Unchanged']
    assert 'there is nothing to load' in page.text and not can_confirm(page)
    for hours in (4, 5):
        page = send(manager, curriculum({ 'code': 'CI-0113', **OUTLINE,
            'hours': { 'theory': hours } }))
        assert support.cells(page, 'outline_changes') == ['It changes: Class hours']
        confirm(manager, page)
    assert [(year, content['hours']['theory']) for _, year, content in outlines()] == [(2020, 3),
        (None, 5)]
    # Another order is another content
    page = send(manager, curriculum({ 'code': 'CI-0113', **OUTLINE, 'hours': { 'theory': 5 },
        'objectives': { 'alfa': 'Probar', 'zeta': 'Reutilizar' } }))
    assert support.cells(page, 'outline_changes')[0].startswith('It changes')

@pytest.mark.usefixtures('plan_id')
def test_warnings(manager):
    """ The contents without objectives, and the objectives without contents, are warnings, which do
    not stop the load (#262) """
    outline = { **OUTLINE, 'concept_map': { 'objects': { 'name': 'Objetos', 'objectives': ['zeta'],
        'concepts': { 'class': 'Clase' } }, 'files': { 'name': 'Archivos' } } }
    page = send(manager, curriculum({ 'code': 'CI-0113', **outline }))
    [text] = support.cells(page, 'outline_changes')
    assert 'contribute to no specific objective: Archivos' in text
    assert 'without contents that contribute to them: Probar' in text
    confirm(manager, page)
    assert len(outlines()) == 1

def test_courses_of_other_units(client, units, plan_id, make_user):
    """ Who heads a unit changes the place in its plan of the courses that others teach, but not
    their names, nor their outlines """
    head = make_user('head', 'professor')
    support.set_head(app, units['ECCI'], head)
    client.login(head)
    page = send(client, curriculum({ 'code': 'MA-0291', 'name': 'Otro', 'term': 2, **OUTLINE }))
    assert 'Term I → Term II' in support.cells(page, 'plan_changes')[0]
    [text] = support.cells(page, 'outline_changes')
    assert 'It keeps its name, Cálculo' in text and 'Its outline was left out' in text
    confirm(client, page)
    assert courses(plan_id)['MA-0291'][:3] == ('Cálculo', 4, 2) and not outlines()

def test_who_may_load(client, units, plan_id, make_user):
    """ Only who manages the unit of the plan loads it """
    other = make_user('other', 'professor')
    support.set_head(app, units['EF'], other)
    text = curriculum({ 'code': 'CI-0113', 'credits': 9 })
    assert send(client, text).status_code in (302, 401, 403)
    client.login(other)
    assert send(client, text).status_code == 403
    assert client.get(f'/unit/{units["ECCI"]}?plan={plan_id}').text.count('load_curriculum') == 0
    assert courses()['CI-0113'][1] == 4

@pytest.mark.usefixtures('plan_id')
@pytest.mark.parametrize('course, error', [
    ({ 'name': 'Sin código' }, 'it has no code'), ('CI-0113', 'it is not an object'),
    ({ 'code': 'CI-0113', 'creditos': 4 }, 'the field creditos is unknown'),
    ({ 'code': 'CI-0113', 'credits': 4.5 }, 'the field credits is not valid'),
    ({ 'code': 'CI-0113', 'credits': 400 }, 'Credits'), ({ 'code': 'CI-0113', 'term': 50 }, 'term'),
    ({ 'code': 'CI-0200', 'credits': 4 }, 'Name'), ({ 'code': 'CI-0200', 'name': 'X' }, 'Credits'),
    ({ 'code': 'CI-0113', 'unit': 'Nadie' }, 'no unit has the name'),
    ({ 'code': 'CI-0113', 'requisites': 'CI-0113' }, 'does not need itself'),
    ({ 'code': 'CI-0113', 'hours': 5 }, 'Class hours'),
    ({ 'code': 'CI-0113', 'description': { 'fr': 'Cours' } }, 'the language fr'),
    ({ 'code': 'OPT-', 'name': 'Optativo', 'credits': 3, 'references': ['Un libro'] },
        'only the courses have an outline'),
    ({ 'include': 'courses/progra2.yaml' }, 'cannot include others'),
    ({ 'code': 'CI-0113', 'concept_map': { 'include': 'map.yaml' } }, 'cannot include others'),
    ({ 'code': 'CI-0113', 'name': '\ud800' }, 'characters that are not valid')])
def test_errors(manager, course, error):
    """ A course with an error stops the whole load, and the page tells where it is and why """
    text = json.dumps({ 'plan': '420705', 'locales': ['es'],
        'courses': [{ 'code': 'CI-0112', 'credits': 9 }, course] })
    page = send(manager, text)
    [(place, message)] = errors(page)
    assert place in ('2', 'courses/progra2.yaml') and error in message
    assert not can_confirm(page)
    manager.post('/admin/plans/1/load', data={ 'text': text, 'confirm': '1' })
    assert courses()['CI-0112'][1] == 4

@pytest.mark.usefixtures('plan_id')
@pytest.mark.parametrize('text, error', [
    (curriculum({ 'code': 'CI-0112' }, plan='420706'), 'the plan 420706, not of 420705'),
    (curriculum(), 'The file has no courses'), ('- CI-0112', 'The file is not a curriculum'),
    ('plan: [', 'not valid YAML'), ('courses: [{code: CI-0112}]', 'does not tell the code'),
    (curriculum({ 'code': 'CI-0112' }, locales=['español']), 'The locales of the file'),
    (curriculum({ 'code': 'CI-0112' }, curso=1), 'The file has the field curso'),
    (curriculum(*({ 'code': 'OPT-' } for _ in range(MAX_PLAN_COURSES + 1))), 'at most 200'),
    (curriculum(*({ 'code': 'OPT-', 'name': 'O', 'credits': 1 } for _ in range(MAX_PLAN_COURSES))),
        'at most 200'),
    ('a: &a [1]\nb: *a', 'aliases are not allowed'), ('', 'must be a YAML or JSON file'),
    ('#' * (MAX_SIZE + 1), 'must be a YAML or JSON file'),
    (b'plan: \xff', 'must be a YAML or JSON file')])
def test_invalid_files(manager, text, error):
    """ A file that is not the curriculum of the plan goes back to its page with the reason """
    page = send(manager, text, follow_redirects=True)
    assert error in html.unescape(page.text)
    assert len(courses()) == 3

@pytest.mark.usefixtures('plan_id')
def test_largest_file(manager):
    """ A file of 1 MiB is loaded, although its confirmation takes more than the fields of other
    forms, whose new lines the browser writes with two characters. A larger confirmation is not """
    text = curriculum({ 'code': 'CI-0112', 'credits': 7 })
    lines, rest = divmod(MAX_SIZE - len(text.encode()), 64)
    text += ('#' * 63 + '\n') * lines + '#' * rest
    assert len(text.encode()) == MAX_SIZE
    assert can_confirm(send(manager, text))
    fields = { 'confirm': '1', 'text': (text + '#').replace('\n', '\r\n') }
    page = manager.post('/admin/plans/1/load', data=fields, follow_redirects=True,
        content_type='multipart/form-data')
    assert 'of up to 1 MiB' in page.text and courses()['CI-0112'][1] == 4
    fields['text'] = text.replace('\n', '\r\n')
    manager.post('/admin/plans/1/load', data=fields, content_type='multipart/form-data')
    assert courses()['CI-0112'][1] == 7
    fields['text'] = '#' * (2 * MAX_SIZE + 1)
    for path in ('/admin/plans/1/load', '/admin/plans/1/import'):
        assert manager.post(path, data=fields,
            content_type='multipart/form-data').status_code == 413
    # The other forms keep the limit of Flask
    fields['text'] = '#' * (MAX_SIZE // 2)
    assert manager.post('/admin/plans/1/import', data=fields,
        content_type='multipart/form-data').status_code == 413

@pytest.mark.usefixtures('plan_id')
def test_read_before_the_lock(client, manager, make_user, monkeypatch):
    """ The file is read without the lock of the units, which the changes of others wait for, and
    only if the user may change the plan """
    locks = []
    read = CurriculumFile.of_text
    def of_text(text: str) -> CurriculumFile:
        locks.append(db.session.scalar(db.text("""SELECT count(*) FROM pg_locks
            WHERE relation = 'academic_units'::regclass AND mode = 'ShareRowExclusiveLock'""")))
        return read(text)
    monkeypatch.setattr(CurriculumFile, 'of_text', of_text)
    confirm(manager, send(manager, curriculum({ 'code': 'CI-0112', 'credits': 7 })))
    assert locks == [0, 0] and courses()['CI-0112'][1] == 7
    client.login(make_user('other', 'professor'))
    assert send(client, curriculum({ 'code': 'CI-0112' })).status_code == 403
    assert len(locks) == 2

@pytest.mark.usefixtures('plan_id')
def test_course_in_several_emphases(manager):
    """ A course that is several times in the plan is once in each emphasis, and the file changes
    the one of the same emphases """
    for name in ('Redes', 'Software'):
        support.add_emphasis(app, 1, name)
    page = send(manager, curriculum(
        { 'code': 'CI-0131', 'name': 'Diseño', 'credits': 4, 'term': 5, 'emphases': ['Redes'] },
        { 'code': 'CI-0131', 'credits': 3, 'term': 6, 'emphases': 'Software' }))
    confirm(manager, page)
    page = send(manager, curriculum({ 'code': 'CI-0131', 'credits': 2, 'emphases': ['Software'] }))
    confirm(manager, page)
    with app.app_context():
        items = Curriculum(db.session.get(StudyPlan, 1)).plan_items
        assert [(item.credits, item.term) for item in items if item.code == 'CI-0131'] == [(4, 5),
            (2, 6)]
    page = send(manager, curriculum({ 'code': 'CI-0140', 'name': 'A', 'credits': 4 },
        { 'code': 'CI-0140', 'credits': 4 }))
    assert 'already has this course' in errors(page)[0][1]

def test_load_from_a_repo(client, units, plan_id, professor, make_repo):
    """ The head of a unit who is a professor loads the curriculum.yaml of one of their repos, with
    the files that it includes, in the commit that they reviewed. A repo may have no courses for the
    judge """
    support.set_head(app, units['ECCI'], professor)
    repo = make_repo(professor, {
        'curriculum.yaml': plans({ 'include': 'plan.yaml' }),
        'plan.yaml': curriculum({ 'include': 'courses/ci0113.yaml' }),
        'courses/ci0113.yaml': yaml.safe_dump({ 'code': 'CI-0113', **OUTLINE,
            'concept_map': { 'include': 'courses/map.yaml' } }),
        'courses/map.yaml': yaml.safe_dump(OUTLINE['concept_map']) })
    client.login(professor)
    page = client.get(f'/unit/{units["ECCI"]}?plan={plan_id}')
    repo_id = re.search(r'<option value="?(\d+)"?>courses', page.text)[1]
    page = client.post(f'/admin/plans/{plan_id}/load', data={ 'repo_id': repo_id })
    assert support.cells(page, 'outline_changes') == ['New']
    # A pull after the review does not change what the user confirms
    repo.commit({ 'courses/ci0113.yaml': 'code: CI-0113\nhours: {theory: 9}\n' })
    confirm(client, page)
    [(_, _, content)] = outlines()
    assert content['hours'] == { 'theory': 3 } and 'objects' in content['concept_map']

@pytest.fixture(name='review')
def fixture_review(client, units, plan_id, professor, make_repo):
    """ A function that gives the head of ECCI a repo with the files, and returns the page with what
    its curriculum changes in the plan 420705, or the page of the unit with the error """
    support.set_head(app, units['ECCI'], professor)
    client.login(professor)
    def send_repo(files: dict):
        make_repo(professor, files)
        return client.post(f'/admin/plans/{plan_id}/load', data={ 'repo_id': '1' },
            follow_redirects=True)
    return send_repo

def test_plan_of_the_list(client, review):
    """ Only the files of the plan of the page are read, from a list with others. The title and the
    start that are not the ones of VygOJ are warnings, and the load does not change them """
    page = review({ 'curriculum.yaml': plans(PLAN,
        { 'code': '420704', 'curriculum': { 'include': 'missing.yaml' } },
        title='Bachillerato', start_year=2017, start_term='I') })
    text = html.unescape(page.text)
    assert 'title of the plan is “Bachillerato” in the repository, but “—” in VygOJ' in text
    assert 'start of the plan is “2017-I” in the repository, but “In preparation” in VygOJ' in text
    confirm(client, page)
    assert courses()['CI-0112'][1] == 9
    with app.app_context():
        plan = db.session.get(StudyPlan, 1)
        assert (plan.title, plan.start_year) == ('', None)

def test_plan_with_the_same_data(review):
    """ A plan with the same start, and without title in the list, has no warnings """
    assert 'in the repository, but' not in review({ 'curriculum.yaml': plans(PLAN) }).text

@pytest.mark.parametrize('text, error', [
    (curriculum(PLAN['courses'][0]), 'has the field plan, but it only has plans'),
    ('plans: []', 'has no plans'), ('plans: 420705', 'has no plans'), ('notes: [a]', 'no plans'),
    (json.dumps({ 'plans': [{}] * (MAX_PLANS + 1) }), f'more than {MAX_PLANS} study plans'),
    (yaml.safe_dump({ 'plans': [{ 'code': '420704', 'curriculum': PLAN }] }),
        'does not have the plan 420705, but these ones: 420704.'),
    (plans(PLAN, 5), 'plan 1 of the list of study plans is not valid: it is not an object'),
    (plans(PLAN, { 'curriculum': PLAN }), 'it has no code'),
    (plans(PLAN, { 'code': True, 'curriculum': PLAN }), 'it has no code'),
    (plans(PLAN, { 'code': '1' * 17, 'curriculum': PLAN }), 'the field code is not valid'),
    (plans(PLAN, { 'code': 420705, 'curriculum': PLAN }), 'it is twice in the list'),
    (plans(PLAN, { 'code': '1' }), 'plan 1 of the list of study plans is not valid: it has no'),
    (plans(PLAN, curso=1), 'the field curso is unknown'),
    (plans(PLAN, title=5), 'the field title is not valid'),
    (plans(PLAN, title='x' * 201), 'the field title is not valid'),
    (plans(PLAN, start_year='2017'), 'the field start_year is not valid'),
    (plans(PLAN, start_year=True), 'the field start_year is not valid'),
    (plans(PLAN, start_year=1899), 'the field start_year is not valid'),
    (plans(PLAN, start_year=2017, start_term='IV'), 'the field start_term is not valid'),
    (plans(PLAN, start_year=2017, start_term=['I']), 'the field start_term is not valid'),
    (plans(PLAN, start_term='I'), 'but not the year'),
    (plans([PLAN]), 'the field curriculum is not valid'),
    (plans({ **PLAN, 'plan': '420706' }), 'the plan 420706, not of 420705'),
    (plans({ 'include': '../plan.yaml' }), '../plan.yaml: '),
    (plans({ 'include': 'missing.yaml' }), 'missing.yaml: '),
    (plans({ 'include': 'other.yaml' }), 'other.yaml: The file has no courses.'),
    (plans({ 'include': 'large.yaml' }), 'large.yaml: ')])
def test_invalid_lists(review, text, error):
    """ A list that is not valid, or without the plan, goes back to its page with the reason, and
    the schema refuses it too, but for what needs more than the value of a field """
    page = review({ 'curriculum.yaml': text, 'other.yaml': 'plan: 420705',
        'large.yaml': '#' * MAX_SIZE })
    assert error in html.unescape(page.text) and not can_confirm(page)
    assert courses()['CI-0112'][1] == 4
    if any(part in error for part in ('not have the plan', 'twice', '420706', '.yaml: ')) \
            and '../' not in error:
        return
    assert not VALIDATORS['curriculum'].is_valid(parse(text, 'curriculum.yaml'))

def test_characters_that_no_page_can_show(client, review):
    """ Half a character (a lone surrogate) in the errors of a list, or of a file that the user
    sends, does not break the page """
    surrogate = '"\\ud800"'
    page = review({ 'curriculum.yaml': f'plans: [{{code: 420705, {surrogate}: 1}}]' })
    assert 'the field ? is unknown' in page.text
    for text in (f'{surrogate}: 1', f'plan: 420705\ncourses: [{{include: {surrogate}}}]'):
        assert '?' in send(client, text, follow_redirects=True).text

@pytest.mark.usefixtures('plan_id')
def test_repos_of_others(client, units, professor, make_user, make_repo):
    """ A user never loads the repo of another one, nor a file that it does not have """
    make_repo(professor, { 'curriculum.yaml': plans(PLAN) })
    other = make_user('other', 'professor')
    support.set_head(app, units['ECCI'], other)
    client.login(other)
    page = client.post('/admin/plans/1/load', data={ 'repo_id': '1' },
        follow_redirects=True)
    assert 'You do not have this repository' in page.text
    assert 'curriculum_repo' not in client.get(f'/unit/{units["ECCI"]}?plan=1').text

@pytest.mark.usefixtures('plan_id')
def test_unused_courses():
    """ A course that leaves the plans stays while it has a published outline, and the one that is
    not published is deleted with its course """
    publish('CI-0112', { 'locales': [] }, 2020)
    with app.app_context():
        course_id = db.session.scalar(db.select(InstitutionCourse.id).filter_by(code='CI-0113'))
        db.session.add(CourseOutline(course_id=course_id, content={ 'locales': [] }))
        plan = db.session.get(StudyPlan, 1)
        for item in list(plan.courses):
            db.session.delete(item)
        delete_unused_courses(plan.degree.institution_id)
        db.session.commit()
    assert [code for code, _, _ in outlines()] == ['CI-0112']
