""" The prerequisites that a student should review before a concept that they do not achieve (#227,
src/courses/concept_prerequisites.py): the concepts that a concept depends on, also through the
ones more general than it and in the maps of other courses, when a concept fails, which
prerequisites are suggested and in which order, and the suggestions in the page of a student for
the professor of their section, in the answers of its saves, and in the course page of the
student. The page in a browser is in browser/test_concept_prerequisites.py. See "Assessment of
concepts" in design/readme.adoc """
import html
import json
import re

import pytest

import conftest
import support
from support import read_concept_map
from test_concept_assessment import assessment, help_rubric
from courses import concept_map
from courses.concept_assessment import ConceptRecord
from courses.concept_prerequisites import (FAILED, MAX_SUGGESTED, OUTSIDE, UNASSESSED,
    prerequisites_to_review)

app = conftest.app

# Values of the criteria of a concept that a student achieves only with much help, and with little
FAILS, PASSES = (1, 1, 1), (2, 2, 2)

# The map of the pages: a loop with a counter needs what every loop needs, a condition, and an
# assignment, and both need variables
MAP = { 'basics': { 'name': 'Basics', 'concepts': {
    'variable': 'Variable',
    'assignment': { 'name': 'Assignment', 'depends_on': ['variable'] },
    'condition': { 'name': { 'en': 'Condition <b>', 'es': 'Condición <b>' },
        'depends_on': ['variable'] },
    'loop': { 'name': 'Loop', 'depends_on': ['condition'] },
    'counter_loop': { 'name': 'Counter loop', 'is_a': ['loop'], 'depends_on': ['assignment'] } } } }

def map_of(requisites: list = (), **concepts) -> concept_map.ConceptMap:
    """ Return the map of a course with the given concepts, by their codes, each one with the
    concepts that it depends on (a list) or its fields, which requires the ones of the given
    maps """
    return read_concept_map({ 'all': { 'concepts': { code: value if isinstance(value, dict)
        else { 'depends_on': value } for code, value in concepts.items() } } },
        requisites=requisites)

def suggested(value, code: str, **values) -> list | None:
    """ Return the prerequisites to review before the concept of the given code of the map, for a
    student with an assessment of the given values in the concept of each name """
    records = { other: ConceptRecord([assessment(*criteria)])
        for other, criteria in values.items() }
    return prerequisites_to_review(code, value, records, help_rubric())

# Prerequisites of a concept -----------------------------------------------------------------------

def test_prerequisites_of_a_concept():
    """ A concept has the prerequisites that it declares, and then the ones of the concepts more
    general than it, the nearest ones first, once each, but not the ones of its prerequisites. The
    more general concept is not a prerequisite, unless it is declared """
    concepts = map_of(a=[], b=['a'], c=['b'], general={ 'depends_on': ['a', 'c'] },
        middle={ 'is_a': ['general'], 'depends_on': ['b'] },
        x={ 'is_a': ['middle'], 'depends_on': ['c'] },
        y={ 'is_a': ['general'], 'depends_on': ['general'] })
    assert concepts.prerequisites('x') == ['c', 'b', 'a']
    assert concepts.prerequisites('y') == ['general', 'a', 'c']
    assert concepts.prerequisites('c') == ['b']
    assert concepts.prerequisites('a') == concepts.prerequisites('unknown') == []

def test_prerequisites_between_courses():
    """ A concept that a course reassesses keeps the prerequisites that it has in the course that
    defines it, and takes the ones that this course adds, which the other one does not have """
    first = map_of(condition=[], loop=['condition'])
    second = read_concept_map({ 'again': { 'reassess': [{ 'loop': { 'depends_on': ['iterator'] } }],
        'concepts': { 'iterator': None } } }, requisites=[first])
    assert second.prerequisites('loop') == ['condition', 'iterator']
    first.link()
    assert first.prerequisites('loop') == ['condition']

def test_limits_of_the_prerequisites(monkeypatch):
    """ The cycles of the relations, which only warn the professor, do not repeat concepts, and a
    concept has up to MAX_PREREQUISITES of them, from as many concepts more general than it """
    cycle = map_of(a={ 'is_a': ['b'], 'depends_on': ['c'] }, b={ 'is_a': ['a'],
        'depends_on': ['a', 'd'] }, c=['a'], d=[])
    assert cycle.prerequisites('a') == ['c', 'd']
    monkeypatch.setattr(concept_map, 'MAX_PREREQUISITES', 2)
    wide = map_of(a=['b', 'c', 'd'], b=[], c=[], d=[])
    assert wide.prerequisites('a') == ['b', 'c']
    tall = map_of(a={ 'is_a': ['b'] }, b={ 'is_a': ['c'] }, c={ 'is_a': ['d'] }, d=['e'], e=[])
    assert not tall.prerequisites('a')
    assert tall.prerequisites('b') == ['e']

# Suggestions --------------------------------------------------------------------------------------

@pytest.mark.parametrize('values, achievement, fails', [
    ((None, None, None), None, False),
    ((1, None, None), 100 / 3, True),
    ((3, None, None), 100, False),
    ((3, 0, None), 300 / 7, True),
    ((2, 2, 2), 200 / 3, False),
    ((1, 1, 1), 100 / 3, True),
    ((3, 3, 0), 70, False),
    ((0, 0, 0), 0, True),
])
def test_concepts_that_fail(values, achievement, fails):
    """ A concept fails when the criteria with values are in the lowest level of the grades, e.g.
    with much help and not with little help: the ones without values do not count, so the first
    criterion of an interview tells it """
    assert ConceptRecord([assessment(*values)]).recorded_achievement(help_rubric()) == (
        achievement if achievement is None else pytest.approx(achievement))
    concepts = map_of(condition=[], loop=['condition'])
    assert suggested(concepts, 'loop', loop=values) == (
        [('condition', UNASSESSED)] if fails else None)

def test_achievement_of_the_recorded_criteria():
    """ The criteria that weigh nothing do not tell whether a concept fails, and the last value of
    each criterion counts, also of an earlier assessment """
    record = ConceptRecord([assessment(0, None), assessment(3, None)])
    assert record.recorded_achievement(help_rubric(0, 100)) is None
    record = ConceptRecord([assessment(0, 3), assessment(3, None)])
    assert record.recorded_achievement(help_rubric(50, 50)) == 100
    assert ConceptRecord().recorded_achievement(help_rubric()) is None

def test_prerequisites_to_review():
    """ The prerequisites of a concept that fails are suggested if they fail too or have no values,
    and the ones behind the ones that fail, but not behind the others. The ones that fail go first,
    the nearest ones before """
    concepts = map_of(a=[], b=[], c=['a'], d=['b', 'c'], e=['b'], x=['e', 'd'])
    assert suggested(concepts, 'x', x=FAILS) == [('e', UNASSESSED), ('d', UNASSESSED)]
    assert suggested(concepts, 'x', x=FAILS, d=FAILS, c=FAILS, b=PASSES) == [('d', FAILED),
        ('c', FAILED), ('e', UNASSESSED), ('a', UNASSESSED)]
    # What is behind a prerequisite that the student achieves is not needed
    assert suggested(concepts, 'x', x=FAILS, d=PASSES, c=FAILS, e=PASSES) == []
    # Nor what is behind one without values, which is the next question
    assert suggested(concepts, 'x', x=FAILS, e=PASSES, b=FAILS) == [('d', UNASSESSED)]

def test_concepts_without_suggestion():
    """ There is nothing to suggest for a concept without values, that the student achieves, or
    that depends on nothing. A concept in a cycle is not a prerequisite of itself """
    concepts = map_of(a=['b'], b=['a'], c=[])
    assert suggested(concepts, 'a') is None
    assert suggested(concepts, 'a', a=PASSES, b=FAILS) is None
    assert suggested(concepts, 'c', c=FAILS) is None
    assert suggested(concepts, 'a', a=FAILS, b=FAILS) == [('b', FAILED)]

def test_prerequisites_out_of_the_course():
    """ A prerequisite that another course defines and this one does not reassess is told last, as
    not assessed, and what is behind it is not """
    first = map_of(variable=[], condition=['variable'], loop=['condition'])
    second = read_concept_map({ 'again': { 'reassess': ['variable', { 'loop': {
        'depends_on': ['iterator'] } }], 'concepts': { 'iterator': None } } }, requisites=[first])
    assert suggested(second, 'loop', loop=FAILS, variable=FAILS) == [('iterator', UNASSESSED),
        ('condition', OUTSIDE)]

def test_limit_of_the_suggestions():
    """ Up to MAX_SUGGESTED prerequisites are suggested, the ones that fail first, and the walk
    ends once it found as many, however long the chain is """
    codes = [f'c{number}' for number in range(50)]
    chain = map_of(**{ code: [other] for code, other in zip(codes, codes[1:]) }, c49=[])
    found = suggested(chain, 'c0', **{ code: FAILS for code in codes })
    assert found == [(code, FAILED) for code in codes[1:MAX_SUGGESTED + 1]]
    wide = map_of(**{ code: [] for code in codes[1:] }, c0=codes[1:9])
    assert suggested(wide, 'c0', c0=FAILS, c8=FAILS) == [('c8', FAILED), ('c1', UNASSESSED),
        ('c2', UNASSESSED), ('c3', UNASSESSED), ('c4', UNASSESSED)]

# Pages --------------------------------------------------------------------------------------------

def enroll_with_map(course_repo, student) -> int:
    """ Enroll the student in a section of the sample course with the concepts of MAP, and return
    the id of the section """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    catalog['progra1']['concept_map'] = MAP
    course_repo.commit({ 'vygoj.json': json.dumps(catalog) })
    section_id = support.add_section(app)
    support.enroll(app, student, section_id)
    return section_id

@pytest.fixture(name='student_page')
def fixture_student_page(client, professor, student, course_repo) -> str:
    """ The student enrolled in a section of the sample course with the concepts of MAP, and its
    professor logged in. Return the URL of the page of the student """
    section_id = enroll_with_map(course_repo, student)
    client.login(professor)
    return f'/section/{section_id}/student/{student.id}'

def suggestions(page: str) -> dict:
    """ Return the texts of the suggestions of the HTML, by the code of their concept, without
    tags, so a name keeps its < only if it is escaped. The minifier of the pages omits the end of
    the paragraphs, so the next cell ends them """
    return { code: ' '.join(html.unescape(re.sub(r'<[^>]*>', ' ', text)).split())
        for code, text in re.findall(r'<p class="?prerequisites"? data-concept="?(\w+)"?>(.*?)'
            r'(?=</p>|</th>|<t[dhr]\b|$)', page, re.DOTALL) }

def assess(client, student_page: str, concept: str, values: tuple, **headers) -> dict:
    """ Record the values of the criteria of the concept, and return the suggestions of the
    answer """
    response = client.post_json(f'{student_page}/concept/{concept}',
        { 'criteria': list(values) }, headers=headers)
    assert response.status_code == 200
    return suggestions(response.get_json()['suggestions'])

def test_suggestions_of_the_page(client, student_page, student, make_user):
    """ Each change of an assessment answers the suggestions of every concept, since the ones of
    the concepts that depend on it change too, with links to the rows of the prerequisites and
    their achievement, and the names of the map escaped. The page shows the same ones, and so
    does the course page to the student, but not to others """
    assert not suggestions(client.get(student_page).text)
    assert assess(client, student_page, 'counter_loop', (1, None, None)) == { 'counter_loop':
        'Review first: Assignment (not assessed yet) · Condition <b> (not assessed yet)' }
    found = assess(client, student_page, 'condition', FAILS)
    assert found == { 'condition': 'Review first: Variable (not assessed yet)',
        'counter_loop': 'Review first: Condition <b> 33% · Assignment (not assessed yet) · '
            'Variable (not assessed yet)' }
    page = client.get(student_page).text
    assert suggestions(page) == found
    assert re.search(r'<a href="?#concept=condition"?>Condition &lt;b(?:>|&gt;)</a> '
        r'<data value="?33"? data-grade-level="?failed"?>33%</data>', page)
    client.login(student)
    assert suggestions(client.get(f'/course/{support.SAMPLE_COURSE}').text) == found
    zoe = make_user('zoe')
    support.enroll(app, zoe, int(student_page.split('/')[2]))
    client.login(zoe)
    assert not suggestions(client.get(f'/course/{support.SAMPLE_COURSE}').text)

def test_suggestions_when_the_prerequisites_are_achieved(client, student_page):
    """ When the student achieves every prerequisite of a concept that fails, the suggestion tells
    that the difficulty is in the concept, and it goes once the concept does not fail """
    assess(client, student_page, 'variable', PASSES)
    assert assess(client, student_page, 'assignment', FAILS) == { 'assignment':
        'Its prerequisites are achieved: the difficulty is in the concept itself' }
    assert not assess(client, student_page, 'assignment', PASSES)

def test_suggestions_in_the_language_of_the_user(client, student_page):
    """ The suggestions are in the language of the user, with the names of the concepts in it """
    found = assess(client, student_page, 'loop', FAILS, **{ 'Accept-Language': 'es' })
    assert found == { 'loop': 'Repasar antes: Condición <b> (sin evaluar)' }
