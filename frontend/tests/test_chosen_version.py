""" The problems and pages of a course in the version of the section that its professor or an
administrator chose in the course page (?section=<id>, #237): every request of them, their media
files (?commit=<commit>), the notice that compares the version with the last one, and what the work
of the professor there changes (src/courses/chosen_version.py). The links that keep the section are
in test_course_views.py, and the browser in browser/test_chosen_version.py. See "Version of a
section" in design/readme.adoc """
import html
import json
import re

import pytest

import conftest
import support
from test_material_dates import PAST, commit_dates
from test_page_questions import (QUIZ, QUIZ_URL, commit_page, needs_asciidoctor, options,
    question_html, quiz_grade, stored_answers)
from test_problems import SOLUTION, age_runs, run
from courses import chosen_version
from courses.course_section import CourseSection, commit_section
from courses.repo_course import RepoCourse
from db import db
from repos.git_repo import GitError
from sanitize import rewrite_relative_url
from users import Progress

app = conftest.app
PROBLEM_URL = '/problem/CI0112/sum'
SEES = 'You see section 001: its version of the course and its dates.'
EARLIER = 'The section shows an earlier version of the course.'
LINK = 'Open the last version'
# Another output of the first test case, so the last version judges sum in another way
OTHER_TEST = { 'intro/sum/tests/output001.txt': '4\n' }
OTHER_STATEMENT = { 'intro/sum/problem.md': '# Sum\n\nThe last statement.\n' }

@pytest.fixture(name='backend', autouse=True)
def fixture_backend(backend):
    """ The fake backend answers the runs of every test """
    return backend

@pytest.fixture(name='section_id')
def fixture_section_id(client, professor, course_repo) -> int:
    """ A section that shows the first commit of the sample course, and its professor logged in.
    Return its id """
    assert course_repo
    client.login(professor)
    return support.add_section(app)

def commit_catalog(course_repo, change, files: dict = None, removed: tuple = ()):
    """ Commit the sample course after change(contents) changes the contents of its section """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    change(catalog['progra1']['contents'][0]['contents'])
    course_repo.commit({ 'vygoj.json': json.dumps(catalog), **(files or {}) }, removed)

def section_commit(section_id: int) -> str:
    """ Return the commit that the section shows """
    with app.app_context():
        return db.session.get(CourseSection, section_id).commit

def notice(client, url: str) -> tuple:
    """ Return the text of the notice of the page of the URL about the chosen version, without its
    link, and the URL of the link to the last version, or None without it """
    page = client.get(url)
    assert page.status_code == 200, url
    # The minified pages omit the end tags of the paragraph and of the item
    match = re.search(r'<ul class="message_log chosen_notice">.*?<p>(.*?)</ul>', page.text,
        re.DOTALL)
    if not match:
        return '', None
    link = re.search(r'<a href="?([^" >]+)', match[1])
    text = re.sub(r'<a .*?</a>', '', match[1], flags=re.DOTALL)
    return (' '.join(html.unescape(re.sub(r'<[^>]*>', '', text)).split()),
        link and link[1])

def grade(user, name: str = 'sum') -> float | None:
    """ Return the grade of the user in the problem or page """
    with app.app_context():
        return db.session.scalar(db.select(Progress.grade).filter_by(user_id=user.id,
            evaluation=name))

def run_in(client, section_id: int, language: str = 'C', files: dict = None):
    """ Run the solution to sum in the version of the section, as its page does """
    age_runs()
    response = client.post_json(f'{PROBLEM_URL}?section={section_id}', { 'action': 'run',
        'language': language, 'files': files or SOLUTION })
    assert response.status_code == 200, response.text

# Every request ------------------------------------------------------------------------------------

def test_problem_of_the_section(client, professor, admin, section_id, course_repo):
    """ The professor and administrators who chose a section get its version of the problem in the
    page, the problem that its script fetches, and its information, and the last one without it """
    course_repo.commit({ **OTHER_STATEMENT, **OTHER_TEST, 'intro/sum/vygoj.json': json.dumps({
        'authors': ['Someone new'] }) })
    for user in (professor, admin):
        client.login(user)
        for query, statement, stdout, hidden in ((f'?section={section_id}',
                'Write the sum of two numbers', '3\n', True), ('', 'The last statement', '4\n',
                False)):
            assert statement in client.get(f'{PROBLEM_URL}{query}').text
            problem = client.post_json(f'{PROBLEM_URL}{query}',
                { 'action': 'fetch_problem' }).get_json()
            assert problem['tests'][0]['stdout'] == stdout
            assert problem['tests'][1].get('hidden', False) is hidden
            assert ('Someone new' in client.get(f'{PROBLEM_URL}/info{query}').text) is not hidden

def test_materials_that_the_last_pull_removed(client, section_id, course_repo):
    """ A problem and a page that the last version does not have open in the version of the section,
    with everything that their pages ask for, and are 404 in the last one """
    assert client.post_json(PROBLEM_URL, { 'action': 'save', 'language': 'C',
        'files': SOLUTION }).status_code == 200
    course_repo.commit({ 'vygoj.json': json.dumps({ 'progra1': { 'type': 'course',
        'name': 'CI0112', 'title': 'Programming I', 'languages': ['c'], 'contents': [{
            'type': 'section', 'folder': 'intro', 'name': 'intro', 'contents': [
                { 'type': 'problem', 'folder': 'echo' }] }] } }) })
    commit, _ = client.get(f'{PROBLEM_URL}/versions?language=C&section={section_id}').get_json()[0]
    for path in (PROBLEM_URL, f'{PROBLEM_URL}/info', f'{PROBLEM_URL}/tests',
            f'{PROBLEM_URL}/versions?language=C', f'{PROBLEM_URL}/versions/{commit}?language=C',
            '/page/CI0112/cursors', '/page/CI0112/cursors/info'):
        query = '&' if '?' in path else '?'
        assert client.get(f'{path}{query}section={section_id}').status_code == 200, path
        assert client.get(path).status_code == 404, path
    text, link = notice(client, f'{PROBLEM_URL}?section={section_id}')
    assert text == (f'{SEES} {EARLIER} The last version does not have this problem. '
        'Your runs here do not change your grade.') and link is None
    assert notice(client, f'/page/CI0112/cursors?section={section_id}') == (
        f'{SEES} {EARLIER} The last version does not have this page.', None)
    # The materials before and after it are the ones of the section
    assert f'/problem/CI0112/echo?section={section_id}' in client.get(
        f'{PROBLEM_URL}?section={section_id}').text

def test_students_see_their_section(client, student, section_id, course_repo):
    """ The version of a student is the one of their section, whatever the URL says, and their page
    has no notice """
    support.enroll(app, student, section_id)
    course_repo.commit({ **OTHER_STATEMENT, 'intro/picture/img/a.png': 'last image' })
    other = support.add_section(app, number=2)
    client.login(student)
    for query in ('', f'?section={other}', f'?commit={course_repo.head()}'):
        page = client.get(f'{PROBLEM_URL}{query}')
        assert 'Write the sum of two numbers' in page.text and 'chosen_notice' not in page.text
        assert client.get(f'/problem/CI0112/picture/files/img/a.png{query}').data \
            == b'\xc2\x89PNG fake image'

def test_section_whose_version_cannot_be_loaded(client, section_id):
    """ A problem or page of a section whose commit git does not have is 404, instead of another
    version that would judge the solutions """
    with app.app_context():
        db.session.get(CourseSection, section_id).commit = 'a' * 40
        db.session.commit()
    for path in (PROBLEM_URL, '/page/CI0112/cursors'):
        assert client.get(f'{path}?section={section_id}').status_code == 404
        assert client.get(path).status_code == 200
    assert client.get(f'/course/CI0112?section={section_id}').status_code == 200

# Media files --------------------------------------------------------------------------------------

def image_url(client, url: str) -> str:
    """ Return the URL of the image of the statement of picture in the page of the URL """
    return html.unescape(re.search(r'<img src="?(/problem/CI0112/picture/files/[^" >]+)',
        client.get(url).text)[1])

def test_images_of_each_version(client, student, section_id, course_repo, backend):
    """ The images of a statement are the ones of its version, in the version of a section, in the
    review of a student, and in the last one """
    assert backend
    support.enroll(app, student, section_id)
    course_repo.commit({ 'intro/picture/img/a.png': 'last image' })
    url = '/problem/CI0112/picture'
    old, last = f'{url}?section={section_id}', url
    review = f'/section/{section_id}/student/{student.id}/problem/picture'
    for page, content, commit in ((old, b'\xc2\x89PNG fake image', section_commit(section_id)),
            (review, b'\xc2\x89PNG fake image', section_commit(section_id)),
            (last, b'last image', course_repo.head())):
        image = image_url(client, page)
        assert image == f'{url}/files/img/a.png?commit={commit}'
        assert client.get(image).data == content, page

def test_commits_that_the_files_do_not_take(client, section_id, course_repo):
    """ Only the commits of the sections of the course choose the version of a file: another one of
    the repo, or a value that is not a commit, gives the last version """
    url = '/problem/CI0112/picture/files/img/a.png'
    between = course_repo.commit({ 'intro/picture/img/a.png': 'between' })
    course_repo.commit({ 'intro/picture/img/a.png': 'last image' })
    for commit in (between, 'a' * 40, 'main', '%00', section_commit(section_id)[:7], '',
            '../../x'):
        response = client.get(f'{url}?commit={commit}')
        assert response.status_code == 200 and response.data == b'last image', commit
    with app.app_context():
        course = RepoCourse.find('CI0112')
        assert commit_section(course.id, section_commit(section_id)).id == section_id
        assert commit_section(course.id + 1, section_commit(section_id)) is None
        assert commit_section(course.id, between) is None

def test_urls_of_files_with_a_commit():
    """ Only the URLs of the files of the content get the commit, before their fragment """
    files_url, commit = '/problem/CI0112/sum/files/', 'c' * 40
    for url, expected in (('img/a.svg', f'{files_url}img/a.svg?commit={commit}'),
            ('./a.svg#layer', f'{files_url}a.svg?commit={commit}#layer'),
            ('a.mp4?x=1#t=5', f'{files_url}a.mp4?x=1&commit={commit}#t=5'),
            ('../../echo', '/problem/CI0112/echo'), ('/img/logo.svg', '/img/logo.svg'),
            ('#intro', '#content_intro'), ('//example.com/a.png', None)):
        assert rewrite_relative_url(url, files_url, commit) == expected, url
    assert rewrite_relative_url('a.svg', files_url) == f'{files_url}a.svg'

# Notice and dates ---------------------------------------------------------------------------------

def test_notice_of_the_version(client, admin, section_id, course_repo):
    """ The notice names the section, and links to the last version only when it is another one """
    url = f'{PROBLEM_URL}?section={section_id}'
    page = f'/page/CI0112/cursors?section={section_id}'
    assert notice(client, PROBLEM_URL) == notice(client, '/page/CI0112/cursors') == ('', None)
    assert notice(client, url) == notice(client, page) == (SEES, None)
    course_repo.commit(OTHER_STATEMENT)
    # The statement changed, but it is judged the same
    assert notice(client, url) == (f'{SEES} {EARLIER}', PROBLEM_URL)
    assert notice(client, page) == (f'{SEES} {EARLIER}', '/page/CI0112/cursors')
    course_repo.commit(OTHER_TEST)
    client.login(admin)
    assert notice(client, url) == (f'{SEES} {EARLIER} The last version judges this problem in '
        'another way, so your runs here do not change your grade.', PROBLEM_URL)

def test_dates_do_not_stop_the_professor(client, professor, course_repo):
    """ The professor sees the dates of the section that they chose, also after they passed, and
    still runs its problems, but not in the course without section """
    commit_dates(course_repo, { 'sum': { 'finish': 3 } })
    section_id = support.add_section(app, **PAST)
    client.login(professor)
    chosen, last = (client.get(url).text for url in (f'{PROBLEM_URL}?section={section_id}',
        PROBLEM_URL))
    assert 'material_dates' in chosen and '2020' in chosen
    assert 'material_dates' not in last and 'closed_notice' not in chosen
    run_in(client, section_id)
    assert grade(professor) == 100

# Runs ---------------------------------------------------------------------------------------------

def test_runs_that_the_last_version_judges_the_same(client, professor, section_id, course_repo, # pylint: disable=too-many-arguments,too-many-positional-arguments
        backend, log_events):
    """ A run in the version of a section changes the grade of the professor if the last version
    judges it the same, and the log has the version that judged it. There is one solution, whose
    versions both versions show """
    course_repo.commit(OTHER_STATEMENT)
    run_in(client, section_id)
    assert grade(professor) == 100 and len(backend.submissions) == 1
    data = log_events('run_new')[0]['data']
    old = section_commit(section_id)
    assert (data['course_commit'], data['problem_commit']) == (old, old)
    versions = client.get(f'{PROBLEM_URL}/versions?language=C').get_json()
    assert len(versions) == 1 and versions == client.get(
        f'{PROBLEM_URL}/versions?language=C&section={section_id}').get_json()
    # The same submission in the last version is not judged again
    assert run(client).status_code == 200
    assert len(backend.submissions) == 1

def test_runs_that_the_last_version_judges_in_another_way(client, professor, section_id, # pylint: disable=too-many-arguments,too-many-positional-arguments
        course_repo, backend, log_events):
    """ The backend judges a run with the test cases of the version of the section, but the grade
    of the professor stays, the one of the last version, also in the page """
    course_repo.commit(OTHER_TEST)
    run_in(client, section_id)
    assert backend.submissions[-1]['problem']['tests'][0]['stdout'] == '3\n'
    assert grade(professor) is None
    assert log_events('run_new')[-1]['data']['course_commit'] == section_commit(section_id)
    age_runs()
    assert run(client).status_code == 200
    assert backend.submissions[-1]['problem']['tests'][0]['stdout'] == '4\n'
    assert grade(professor) == 100
    assert log_events('run_new')[-1]['data']['course_commit'] == course_repo.head()
    backend.answer = lambda submission: { 'results': [] }
    run_in(client, section_id, files={ 'solution.c': 'int main() { return 1; }\n' })
    assert grade(professor) == 100
    page = client.get(f'{PROBLEM_URL}?section={section_id}').text
    assert re.search(r"data-graded-languages=[\"']?\[\]", page)
    # The solution is kept in any case
    assert len(client.get(f'{PROBLEM_URL}/versions?language=C').get_json()) == 2

def test_runs_in_some_languages(client, professor, course_repo):
    """ A problem that the last version judges the same only in some languages changes the grade of
    the professor in them """
    section_id = support.add_section(app)
    config = json.loads(support.SAMPLE_FILES['intro/sum/vygoj.json'])
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ **config, 'languages': ['c'] }) })
    client.login(professor)
    text, _ = notice(client, f'{PROBLEM_URL}?section={section_id}')
    assert text == (f'{SEES} {EARLIER} Your runs here change your grade only in these languages, '
        'which the last version judges in the same way: C.')
    run_in(client, section_id, 'Python', { 'app.py': 'print(3)\n' })
    assert grade(professor) is None
    run_in(client, section_id)
    assert grade(professor) == 100

def test_last_version_that_git_cannot_read(client, professor, section_id, course_repo,
        monkeypatch):
    """ When git cannot read the problem of the last version, the one of the section still opens and
    runs, and the grade stays """
    course_repo.commit(OTHER_STATEMENT)
    find = chosen_version.ChosenVersion.find
    def failing(_material):
        raise GitError('git took too long')
    monkeypatch.setattr(chosen_version.ChosenVersion, 'find',
        staticmethod(lambda material, code, load: find(material, code, failing)))
    assert notice(client, f'{PROBLEM_URL}?section={section_id}') == (f'{SEES} {EARLIER} The judge '
        'could not compare it with the last version, so your runs here do not change your grade. '
        'Reload the page later.', None)
    run_in(client, section_id)
    assert grade(professor) is None

def test_course_that_the_repo_does_not_have(client, professor, section_id, course_repo):
    """ The professor of a hidden course, which has no last pull, runs its problems in the version
    of its only section, which gives their grade """
    course_repo.commit({ 'vygoj.json': json.dumps({ 'other': { 'type': 'course',
        'name': 'CI9999', 'title': 'Other' } }) })
    with app.app_context():
        assert RepoCourse.find('CI0112').hidden
    assert notice(client, f'{PROBLEM_URL}?section={section_id}') == (SEES, None)
    run_in(client, section_id)
    assert grade(professor) == 100

# Questions ----------------------------------------------------------------------------------------

def answer_in(client, section_id: int, question: str, option: str, script: bool = True):
    """ Answer the single choice of the question of the quiz in the version of the section, with
    the URL that its form has, or the one that it had if it takes no answers """
    page = client.get(f'{QUIZ_URL}?section={section_id}').text
    form = question_html(page, question)
    action = re.search(r'action="?([^" >]+)', form)[1]
    assert html.unescape(action) == f'{QUIZ_URL}/answer?section={section_id}'
    return client.post(action, data={ 'question': question,
        f'answer:{question}': options(form, question).get(option, '1') },
        headers={ 'Accept': 'application/json' } if script else {})

@needs_asciidoctor
def test_answers_to_the_same_questions(client, professor, course_repo, log_events):
    """ A page whose questions are the ones of the last version takes the answers of the professor,
    which both versions show, also without scripts, whose answer returns to the section """
    commit_page(course_repo, 'quiz', QUIZ)
    section_id = support.add_section(app)
    commit_page(course_repo, 'quiz', QUIZ.replace('Before the questions.', 'Another text.'))
    client.login(professor)
    url = f'{QUIZ_URL}?section={section_id}'
    assert 'Before the questions.' in client.get(url).text
    assert notice(client, url) == (f'{SEES} {EARLIER}', QUIZ_URL)
    response = answer_in(client, section_id, 'cursor_count', 'Two')
    assert response.status_code == 200 and quiz_grade(professor) == 40
    # The new state of the question sends its next answers to the same version
    assert f'/answer?section={section_id}' in response.get_json()['html']
    assert log_events('answer')[0]['data']['course_commit'] == section_commit(section_id)
    for page in (url, QUIZ_URL):
        assert re.search(r'data-status="?solved', question_html(client.get(page).text,
            'cursor_count'))
    response = answer_in(client, section_id, 'cursor_count', 'Two', script=False)
    assert response.status_code == 303 and response.headers['Location'] == url
    page = client.get(url).text
    drawn = 'first' if question_html(page, 'first') else 'second'
    response = answer_in(client, section_id, drawn, 'Yes', script=False)
    assert response.headers['Location'] == f'{url}#question_{drawn}'

@needs_asciidoctor
def test_questions_that_changed(client, professor, course_repo):
    """ A page whose questions changed in the last version takes no answers in the version of a
    section, and does not show the ones of the professor, which are the ones of the last version.
    Its professor sees the changes of its questions only in the last version """
    commit_page(course_repo, 'quiz', QUIZ)
    section_id = support.add_section(app)
    commit_page(course_repo, 'quiz', QUIZ.replace('- ( ) One\n+\n[feedback]\nA file may be opened '
        'to read and write at once.\n- (x) Two\n', '- (x) Two\n- ( ) One\n'))
    client.login(professor)
    assert client.post(f'{QUIZ_URL}/answer', data={ 'question': 'cursor_count',
        'answer:cursor_count': '1' }, headers={ 'Accept': 'application/json' }).status_code == 200
    before = stored_answers(), quiz_grade(professor)
    url = f'{QUIZ_URL}?section={section_id}'
    assert notice(client, url) == (f'{SEES} {EARLIER} The last version has other questions, so the '
        'ones here take no answers, and do not show the ones that you gave.', QUIZ_URL)
    page = client.get(url).text
    question = question_html(page, 'cursor_count')
    assert 'checked' not in question and 'type="submit"' not in question
    assert 'data-status="open"' in question.replace('data-status=open', 'data-status="open"')
    assert 'id="page_points"' not in page and 'id=page_points' not in page
    response = answer_in(client, section_id, 'cursor_count', 'Two')
    assert response.status_code == 409
    assert response.get_json() == { 'error': 'This question takes no more answers.' }
    assert (stored_answers(), quiz_grade(professor)) == before
    assert re.search('id="?page_points', client.get(QUIZ_URL).text)

@needs_asciidoctor
def test_changes_that_make_other_questions(client, professor, course_repo):
    """ The questions of a page are other ones if a bank or a question was added, removed, or moved,
    or if their points, attempts, or right answers changed """
    commit_page(course_repo, 'quiz', QUIZ)
    section_id = support.add_section(app)
    client.login(professor)
    second = QUIZ.index('[questions%hide_answers')
    for changed, same in ((QUIZ, True), (QUIZ.replace('points=2', 'points=3'), False),
            (QUIZ.replace('attempts=2', 'attempts=3'), False),
            (QUIZ.replace('choose=1', 'choose=2'), False), (QUIZ[:second], False),
            (QUIZ.replace('[[first]]', '[[zeroth]]'), False),
            (QUIZ.replace('- (x) rewind\n- ( ) ftell', '- ( ) rewind\n- (x) ftell'), False),
            (QUIZ.replace('After the banks.', 'The end.'), True)):
        commit_page(course_repo, 'quiz', changed + '\nLast.\n')
        text, _ = notice(client, f'{QUIZ_URL}?section={section_id}')
        assert ('other questions' not in text) is same, changed
