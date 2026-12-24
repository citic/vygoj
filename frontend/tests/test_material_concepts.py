""" The concepts of the problems and pages of a course in its pages (#207): the ones that are read
with their points, without loading the materials, the Concepts column of the contents of the
course, whose links filter them by a concept, with the marks of the concepts that the map of the
course lacks, only for its professor, and the same links and marks in the information panel of a
problem; and the problems and pages that cover each concept in the page of a section """
import html
import json
import re

import pytest

import conftest
import support
from test_concept_map import MAP, commit_concepts, loaded_materials, sample_problem
from test_courses import section_progress
from test_page_questions import needs_asciidoctor
from content.material_cache import MaterialCache
from courses import concept_map
from courses.concept_map import read_concept_map
from courses.course_controller import CourseController
from courses.material_concepts import concept_query, contents_concepts
from courses.material_points import concepts_of
from courses.repo_course import RepoCourse

app = conftest.app

# Link of a concept in a page, with its search, its code, its other attributes, and its name
CONCEPT_LINK = re.compile(r'<a class="?concept"? href="?/course/CI0112\?q=([^ ">]+)"? '
    r'data-concept="?([^ ">]+)"?([^>]*)>([^<]*)</a>')

def concept_cells(response) -> list:
    """ Return the cells of the Concepts column of the rows of the contents of the course page, as
    lists of (code, name, whether it is marked as lacking), and the titles of their warnings """
    rows = re.findall(r'<td class="?concepts"?>(.*?)</td>', response.text, re.DOTALL)
    return [([(html.unescape(code), html.unescape(name), 'data-lacking' in rest)
            for _, code, rest, name in CONCEPT_LINK.findall(row)],
        [html.unescape(title) for title in re.findall(
            r'class="concept_warning[^>]*? title="([^"]*)"', row)]) for row in rows]

@pytest.mark.parametrize('code, query', [('loop', 'concept:loop'),
    ('nested loops', 'concept:"nested loops"'), ('a "b" c', 'concept:"a b c"'),
    ('say"hi"', 'concept:sayhi'), ('a:b', 'concept:a:b')])
def test_search_of_a_concept(code: str, query: str):
    """ The search of a concept has its code, between quotes if it has spaces, without its own """
    assert concept_query(code) == query

def test_similar_concepts_are_searched_once(monkeypatch):
    """ The map compares each code that it lacks with its concepts once, up to a number of
    codes """
    concepts = read_concept_map(MAP)
    assert (concepts.similar('stdot'), concepts.similar('mutex')) == ('stdout', None)
    monkeypatch.setattr(concept_map.difflib, 'get_close_matches', None)
    assert concepts.lack_warning('stdot') == ('similar_concept',
        { 'concept': 'stdot', 'similar': 'stdout' })
    assert concepts.lack_warning('mutex') == ('unknown_concept', { 'concept': 'mutex' })
    monkeypatch.setattr(concept_map, 'MAX_CONCEPTS', 2)
    assert concepts.similar('prinft') is None

def test_concepts_of_the_contents():
    """ The concepts of the contents have their names and synonyms in the language of the user, and
    only when they are checked, the marks and warnings of the ones that the map lacks. A course
    without a map has no mistakes, and materials without concepts are left out """
    cited = { 'sum': ('printf', 'stdot'), 'echo': () }
    course = sample_problem(MAP).get_course()
    with app.test_request_context():
        plain = contents_concepts(course, cited, 'es', False)
        assert list(plain) == ['sum'] and not plain['sum']['warnings']
        assert plain['sum']['concepts'] == [
            { 'code': 'printf', 'query': 'concept:printf', 'name': 'Imprimir',
                'synonyms': ['imprimir'] },
            { 'code': 'stdot', 'query': 'concept:stdot', 'name': 'stdot', 'synonyms': [] }]
        checked = contents_concepts(course, cited, 'en', True)['sum']
        assert [concept.get('lacking', False) for concept in checked['concepts']] == [False, True]
        assert checked['warnings'] == [
            'The concept stdot is not in the concept map of the course: did you mean stdout?']
        course = sample_problem(None).get_course()
        assert not contents_concepts(course, cited, 'en', True)['sum']['warnings']

@needs_asciidoctor
def test_concepts_are_read_with_the_points(professor, course_repo):
    """ The values of the materials have the concepts of their entries and files, the same as the
    loaded ones, without loading the problems; the ones of hidden materials are left out """
    assert professor
    commit_concepts(course_repo)
    with app.test_request_context():
        MaterialCache.clear()
        course = CourseController.load_course(
            RepoCourse.find(support.SAMPLE_COURSE))
        values = CourseController.material_values(course)
        cited = concepts_of(values)
        assert cited['sum'] == ('stdout', 'stdot', 'printf', 'nested', 'stdin')
        assert cited['echo'] == ()
        assert 'sum' not in concepts_of(values, { 'sum' })
    assert cited == { name: tuple(material.concepts)
        for name, material in loaded_materials().items() }

@needs_asciidoctor
def test_concepts_column_of_the_professor(client, professor, course_repo):
    """ The contents of a course have a column with the concepts of each problem and page, as
    links to the contents filtered by them. Its professor sees the ones that the map lacks marked,
    after an icon that tells how to fix each one """
    commit_concepts(course_repo)
    client.login(professor)
    response = client.get('/course/CI0112')
    assert support.cells(response, 'concepts', 'th') == ['Concepts']
    section, *cells = concept_cells(response)
    assert section == ([], [])
    assert cells[0] == ([('stdout', 'Standard output', False), ('stdot', 'stdot', True),
            ('printf', 'Imprimir', False), ('nested', 'nested', True),
            ('stdin', 'Standard input', False)],
        ['The concept stdot is not in the concept map of the course: did you mean stdout?\n'
            'The concept nested is not in the concept map of the course: add it to the map, or '
            'fix its code'])
    assert cells[1:3] == [([], []), ([], [])]
    assert [code for code, _, _ in cells[3][0]] == ['stdout', 'fopen', 'cursor']

def test_concepts_column_of_the_students(client, student, admin, professor, course_repo):
    """ Students and administrators see the same concepts, in their language, without the marks
    nor the warnings, which only the professor may fix """
    assert professor
    commit_concepts(course_repo)
    support.enroll(app, student, support.add_section(app))
    for user in (student, admin):
        client.login(user)
        response = client.get('/course/CI0112', headers={ 'Accept-Language': 'es' })
        assert concept_cells(response)[1] == ([('stdout', 'Salida estándar', False),
            ('stdot', 'stdot', False), ('printf', 'Imprimir', False),
            ('nested', 'nested', False), ('stdin', 'Standard input', False)], [])
        assert 'data-lacking' not in response.text and 'concept_warning' not in response.text

def test_no_concepts_column(client, student, professor, course_repo):
    """ A course whose materials cite no concepts has no column for them, nor one whose only
    problem that cites some is a draft, for its students """
    client.login(professor)
    assert not support.cells(client.get('/course/CI0112'), 'concepts', 'th')
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'concepts': ['secret'],
        'status': 'draft' }) })
    assert concept_cells(client.get('/course/CI0112'))[1][0] == [('secret', 'secret', True)]
    support.enroll(app, student, support.add_section(app))
    client.login(student)
    response = client.get('/course/CI0112')
    assert not support.cells(response, 'concepts', 'th') and 'secret' not in response.text

def test_search_of_the_url(client, professor, course_repo):
    """ The page fills the search of the contents with the one of the URL, escaped and bounded """
    assert course_repo
    client.login(professor)
    page = client.get('/course/CI0112', query_string={ 'q': '"><script>x</script>' }).text
    assert '<script>x' not in page and '&gt;&lt;script&gt;x' in page
    page = client.get('/course/CI0112', query_string={ 'q': 'z' * 1000 }).text
    assert 'z' * 200 in page and 'z' * 201 not in page

def test_links_of_the_information_panel(client, professor, course_repo):
    """ The concepts of the information panel of a problem link to the contents of its course
    filtered by them """
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({
        'concepts': ['addition', 'whole numbers'] }) })
    client.login(professor)
    page = client.get('/problem/CI0112/sum/info').text
    assert CONCEPT_LINK.findall(page)[0][:2] == ('concept:addition', 'addition')
    assert 'q=concept:%22whole+numbers%22' in page

def test_marks_of_the_information_panel(client, student, admin, professor, course_repo):
    """ The information panel marks the concepts that the map lacks, after the same warning as the
    contents of the course, only for the professor who owns the course. A course without a map has
    no marks """
    config = json.dumps({ 'concepts': ['addition', 'outptu', 'mutex'] })
    course_repo.commit({ 'intro/sum/vygoj.json': config })
    support.enroll(app, student, support.add_section(app))
    client.login(professor)
    page = client.get('/problem/CI0112/sum/info').text
    assert [(code, 'data-lacking' in rest) for _, code, rest, _ in CONCEPT_LINK.findall(page)] == [
        ('addition', False), ('outptu', True), ('mutex', True)]
    titles = re.findall(r'class="concept_warning[^>]*? title="([^"]*)"', page)
    assert [html.unescape(title) for title in titles] == [
        'The concept outptu is not in the concept map of the course: did you mean output?\n'
        'The concept mutex is not in the concept map of the course: add it to the map, or fix its '
        'code']
    for user in (student, admin):
        client.login(user)
        page = client.get('/problem/CI0112/sum/info').text
        assert len(CONCEPT_LINK.findall(page)) == 3
        assert 'data-lacking' not in page and 'concept_warning' not in page
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    del catalog['progra1']['concept_map']
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    client.login(professor)
    page = client.get('/problem/CI0112/sum/info').text
    assert len(CONCEPT_LINK.findall(page)) == 3 and 'data-lacking' not in page

def test_contents_of_each_concept_of_a_section(client, professor, course_repo):
    """ The table of the concepts of a section has the problems that cite each concept of the map,
    in the order and with the numbers of the course page, their URLs, whose links come back to the
    section, and which ones are drafts, in the version of the course that the section shows. The
    concepts out of the map have no row """
    course_repo.commit({
        'intro/picture/vygoj.json': json.dumps({ 'concepts': ['output', 'mutex'] }),
        'intro/sum/vygoj.json': json.dumps({ 'concepts': ['output', 'addition'] }),
        'intro/echo/vygoj.json': json.dumps({ 'concepts': ['mutex', 'addition'],
            'status': 'draft' }) })
    section_id = support.add_section(app)
    course_repo.commit({ 'intro/sum/vygoj.json': json.dumps({ 'concepts': ['cursor'] }) })
    client.login(professor)
    progress = section_progress(client.get(f'/section/{section_id}'), 'concepts')
    assert { row['code']: row.get('materials') for row in progress['contents'] } == {
        'basics': None, 'addition': ['sum', 'echo'], 'output': ['sum', 'picture'], 'files': None,
        'cursor': [] }
    query = f'?section={section_id}'
    assert progress['materials'] == {
        'sum': { 'number': '1.1', 'title': 'Sum of two numbers',
            'url': f'/problem/CI0112/sum{query}', 'draft': False },
        'echo': { 'number': '1.2', 'title': 'Echo', 'url': f'/problem/CI0112/echo{query}',
            'draft': True },
        'picture': { 'number': '1.3', 'title': 'Picture',
            'url': f'/problem/CI0112/picture{query}', 'draft': False } }

@needs_asciidoctor
def test_pages_that_cover_a_concept(client, professor, course_repo):
    """ A page without questions covers the concepts that it cites too """
    commit_concepts(course_repo)
    section_id = support.add_section(app)
    client.login(professor)
    progress = section_progress(client.get(f'/section/{section_id}'), 'concepts')
    materials = { row['code']: row['materials'] for row in progress['contents']
        if row['type'] == 'concept' }
    assert materials['stdout'] == ['sum', 'cursors'] and materials['printf'] == ['sum']
    assert progress['materials']['cursors']['url'] == f'/page/CI0112/cursors?section={section_id}'
