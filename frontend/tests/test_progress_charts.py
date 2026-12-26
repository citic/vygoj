""" The charts of the progress of a student in a section (#226, src/profiles/progress_charts.py):
the mastery of the concepts by level and criterion of the rubric, the grade of the section and what
each component of its assessment scheme adds to it, their weeks, and who sees them: the student in
their page and in the Concepts tab of the course page, and the professor in the Profile tab of the
page of the student. The history of the grades is in test_grade_history.py. See "Progress of a
student" in design/readme.adoc """
import datetime
import re
import types

import pytest

import conftest
import support
from support import read_concept_map
from test_concept_assessment import apply_concepts_rubric, assessment, help_rubric
from test_grade_history import add_grade
from test_rubrics import BANDS, HELP, rubric_of, scale_of
from test_task_grades import add_component
from courses.concept_assessment import ConceptAssessment, ConceptRecord
from courses.rubric import CONTINUOUS, DISCRETE, RubricCriterion
from courses.section_calendar import WEEK, today, week_start
from courses.student_concepts import StudentConcepts
from db import db
from profiles.area_chart import AreaChart, Series, week_moments
from profiles.progress_charts import (GradeChart, MasteryChart, area_values, component_series,
    level_cells)
from users import Progress

app = conftest.app
FIGURE = re.compile(r'<figure class="?chart_figure (mastery|grade_history).*?</figure>', re.DOTALL)
TERM_CODE = support.TERM_CODE

# Mastery of the concepts --------------------------------------------------------------------------

def concepts_of(records: dict, rubric=None, count: int = 4) -> StudentConcepts:
    """ Return some concepts (c0, c1...) with the given assessments, not stored """
    concept_map = read_concept_map({ 'basics': {
        'concepts': { f'c{index}': f'C{index}' for index in range(count) } } })
    return StudentConcepts(types.SimpleNamespace(name='CI0112', concept_map=concept_map), None,
        TERM_CODE, rubric or help_rubric(), records)

def aged(days: int, *values) -> ConceptAssessment:
    """ Return an assessment of some days ago with the given values, not stored """
    record = assessment(*values)
    record.created -= datetime.timedelta(days=days)
    return record

def test_shares_of_the_concepts():
    """ Each concept counts 1, shared by the weights of the criteria (0.3, 0.4, 0.3), in the area
    of the level of its last value in each one, from the highest level. What the student does not
    achieve is in none """
    with app.test_request_context():
        chart = MasteryChart([], concepts_of({}))
        assert [(series.group, series.name, series.color, series.pattern)
            for series in chart.series[:4]] == [('Without help', 'C0', 'color1', 'pattern1'),
            ('Without help', 'C1', 'color1', 'pattern2'),
            ('Without help', 'C2', 'color1', 'pattern3'),
            ('Little help', 'C0', 'color2', 'pattern1')]
        assert len(chart.series) == 9
        records = { 'c0': ConceptRecord([assessment(3, 3, 3)]),
            'c1': ConceptRecord([assessment(3, 2, 0)]),
            # The last value of each criterion counts, also when it is lower
            'c2': ConceptRecord([assessment(3, 3, None), assessment(1, None, None)]),
            # A concept that the map does not have anymore, and values of an older rubric
            'gone': ConceptRecord([assessment(3, 3, 3)]),
            'c3': ConceptRecord([assessment(None, None, None, 3)]) }
        assert chart.shares(records) == pytest.approx([0.6, 0.8, 0.3, 0, 0.4, 0, 0.3, 0, 0])
        assert chart.shares({}) == [0] * 9
        assert chart.shared_text() == 'C0 0.3, C1 0.4, C2 0.3'

def test_mastery_over_the_weeks():
    """ Each week has the assessments until its last day, so an area may go down, and the last
    point has all of them """
    with app.test_request_context():
        first = week_start(today()) - 2 * WEEK
        days = (today() - first).days
        records = { 'c0': ConceptRecord([aged(days, 3, 3, 3), aged(0, 2, 2, 2)]),
            'c1': ConceptRecord([aged(days + 3, 3, 3, 3)]) }
        chart = MasteryChart([first + index * WEEK for index in range(4)], concepts_of(records))
        totals = [[round(sum(values[start:start + 3]), 2) for start in (0, 3)]
            for _, values in chart.points]
        assert totals == [[1, 0], [2, 0], [2, 0], [1, 1]]
        assert chart.points[-1][0] == pytest.approx(2 + (days % 7 + 1) / 7)
        weeks = chart.weeks()
        assert [week.total for week in weeks] == ['2', '2', '2']
        assert weeks[-1].summary.endswith('. Without help: 1, Little help: 1, Much help: 0. '
            'Total: 2 of 4 concepts')
        assert len(chart.areas()) == 6
        assert chart.groups() == [['Without help', 3], ['Little help', 3], ['Much help', 3]]
        assert [name for _, _, name in chart.legend()] == ['Without help', 'Little help',
            'Much help', 'C0', 'C1', 'C2']

def test_rubrics_that_do_not_fit():
    """ The colors are the levels and the patterns the criteria of any rubric with a scale, up to
    four of each. The chart of the others has only the achievement """
    with app.test_request_context():
        help_scale, bands = scale_of(DISCRETE, HELP), scale_of(CONTINUOUS, BANDS)
        # A criterion that weighs nothing has no area
        assert len(level_cells(rubric_of([50, 0, 50], help_scale))) == 6
        assert len(level_cells(rubric_of([25] * 4, help_scale))) == 12
        mixed = rubric_of([50], help_scale)
        mixed.criteria.append(RubricCriterion(position=1, name='C1', weight=50, scale=bands,
            scale_id=2))
        for rubric in (rubric_of([20] * 5, help_scale), rubric_of([100], bands), mixed):
            assert not level_cells(rubric)
        chart = MasteryChart([], concepts_of({}, rubric_of([40, 60], bands)))
        assert [(series.name, series.color) for series in chart.series] == [
            ('Achievement', 'color1')]
        records = { 'c0': ConceptRecord([assessment(80, 55.5)]),
            'c1': ConceptRecord([assessment(100, 100)]), 'c2': ConceptRecord() }
        assert chart.shares(records) == pytest.approx([1.653])
        assert not chart.groups()

@pytest.mark.parametrize('count, values', [(1, [0, 1]), (4, [0, 1, 2, 3, 4]),
    (7, [0, 2, 4, 7]), (24, [0, 5, 10, 15, 20, 24]), (42, [0, 10, 20, 30, 42]),
    (103, [0, 50, 103])])
def test_lines_of_the_concepts(count, values):
    """ The axis ends in the number of concepts of the course, far from the line below it """
    with app.test_request_context():
        assert MasteryChart([], concepts_of({}, count=count)).values() == values

# Areas --------------------------------------------------------------------------------------------

def test_moments_of_the_weeks():
    """ The points are before the first week, the end of each week, and now, the last one """
    with app.app_context():
        this_week, day = week_start(today()), datetime.timedelta(days=1)
        now = 1 + ((today() - this_week).days + 1) / 7
        starts = [this_week - WEEK, this_week, this_week + WEEK]
        assert week_moments(starts) == [(0, this_week - WEEK - day), (1, this_week - day),
            (pytest.approx(now), None)]
        assert week_moments([this_week - 3 * WEEK, this_week - 2 * WEEK]) == [
            (0, this_week - 3 * WEEK - day), (1, this_week - 2 * WEEK - day), (2, None)]
        assert not week_moments([this_week + WEEK])

def test_geometry_of_the_areas():
    """ Each area is over the ones below it, and the ones that are always 0 are not drawn """
    with app.test_request_context():
        start = week_start(today()) - WEEK
        series = [Series(name, f'color{number}') for number, name in enumerate('abc', 1)]
        chart = AreaChart([start], series, [(0, [0, 0, 0]), (1, [25, 0, 50])], 100)
        assert [(area.name, path) for area, path in chart.areas()] == [
            ('a', 'M40.0,174.0 L632.0,133.0 L632.0,174.0 L40.0,174.0 Z'),
            ('c', 'M40.0,174.0 L632.0,51.0 L632.0,133.0 L40.0,174.0 Z')]
        assert not chart.is_empty()
        assert AreaChart([start], series, [(0, [0, 0, 0])], 100).is_empty()

# Grade --------------------------------------------------------------------------------------------

def test_areas_of_the_components():
    """ The components are in the order of the scheme, with the names of the professor, and the
    ones beyond the colors share the last area """
    with app.test_request_context():
        keys = ['exercises', 'concepts', *(f'tasks{number}' for number in range(2, 10))]
        names = { key: key.upper() for key in keys[2:] }
        assert [series.name for series in component_series(keys[:3], names)] == ['Exercises',
            'Concepts', 'TASKS2']
        series = component_series(keys, names)
        assert [area.color for area in series] == [f'color{number}' for number in range(1, 9)]
        assert series[-1].name == 'Others'
        assert area_values(dict.fromkeys(keys, 10)) == [10] * 7 + [30]
        assert GradeChart([], [], [], 100).values() == [0, 20, 40, 60, 80, 100]

@pytest.fixture(name='progress')
def fixture_progress(student, course_repo) -> tuple:
    """ A section that started 30 days ago, whose scheme has the exercises (30%), the concepts
    (50%), and 4 quizzes, the best 3 of which count (20%), and the work of the student in it:
    sum, which weighs 3 of 4, 50 some 20 days ago and 100 now, a quiz, and addition, a concept of
    4, whose weight is 1. Return the ids of the section and of the component """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    support.enroll(app, student, section_id)
    component_id = add_component(section_id)
    for days, grade in ((20, 50), (6, 100)):
        add_grade(student, days, grade, evaluation='sum')
    add_grade(student, 13, 90, component_id=component_id, task_number=1)
    with app.app_context():
        db.session.add(Progress(user_id=student.id, course='CI0112', section_code=TERM_CODE,
            evaluation='sum', grade=100))
        db.session.execute(db.text('INSERT INTO task_grades (user_id, course, section_code,'
            " component_id, task_number, score, student_notes, professor_notes, updated) VALUES"
            " (:user_id, 'CI0112', :code, :component_id, 1, 90, '', '', now())"),
            { 'user_id': student.id, 'code': TERM_CODE, 'component_id': component_id })
        record = aged(13, 3, 2, 0)
        db.session.add(ConceptAssessment(user_id=student.id, course='CI0112',
            section_code=TERM_CODE, concept_code='addition', created=record.created,
            updated=record.updated, criterion_values=record.criterion_values))
        db.session.commit()
    return section_id, component_id

def figures(response) -> dict:
    """ Return the HTML of the charts of the progress in the page, by their class """
    assert response.status_code == 200
    return { match[1]: match[0] for match in FIGURE.finditer(response.text) }

def rows(figure: str) -> list:
    """ Return the numbers of each week of the table of a chart, as texts """
    body = figure[figure.index('<tbody'):]
    return [re.findall(r'<td class="?count"?>([^<]*)', row) for row in body.split('<tr')[1:]]

def test_grade_over_the_weeks(client, professor, student, progress):
    """ The chart has what each component adds to the grade of the section, whose sum is the grade
    of the header of the page: 100 in sum, 75% of the exercises, weighs 30%, 14.17 of the
    concepts 50%, and 30 of the quizzes 20% """
    client.login(professor)
    response = client.get(f'/section/{progress[0]}/student/{student.id}')
    chart = figures(response)['grade_history']
    numbers = rows(chart)
    assert numbers[0] == ['0', '0', '0', '0']
    assert ['11.3', '0', '0', '11.3'] in numbers
    assert numbers[-1] == ['22.5', '7.1', '6', '35.6']
    assert re.search(r'<data value="?36"?[^>]*>36%</data>', response.text)
    assert 'Grade: 35.6 (Exercises: 22.5, Concepts: 7.1, Quizzes: 6)' in chart

def test_grade_without_history(client, professor, student, progress):
    """ The grades from before the history are only in the last week, so the chart always ends in
    the grade of the student """
    with app.app_context():
        db.session.execute(db.text('DELETE FROM grade_history'))
        db.session.commit()
    client.login(professor)
    numbers = rows(figures(client.get(
        f'/section/{progress[0]}/student/{student.id}'))['grade_history'])
    assert numbers[-1] == ['22.5', '7.1', '6', '35.6']
    assert all(row[0] == row[2] == '0' for row in numbers[:-1])

def test_mastery_in_the_page(client, professor, student, progress):
    """ The chart of the concepts names the levels and criteria of the rubric of VygOJ """
    client.login(professor)
    chart = figures(client.get(f'/section/{progress[0]}/student/{student.id}'))['mastery']
    assert rows(chart)[-1] == ['0.3', '0', '0', '0', '0.4', '0', '0', '0', '0', '0.7']
    assert re.search(r'<th scope="?colgroup"?[^>]*>([^<]*)', chart)[1] == 'Achieves it without help'
    assert 'Each concept counts as 1, shared by its criteria: Explains 0.3, Applies 0.4,' in chart
    assert 'of 3 concepts' in chart
    # The patterns of the areas are the ones of the chart
    ids = set(re.findall(r'<pattern id="?([^" >]+)', chart))
    assert ids == { f'section_mastery_pattern{number}' for number in (1, 2, 3) }
    assert set(re.findall(r'url\(#([^)]+)\)', chart)) <= ids

def test_other_rubrics_in_the_page(client, professor, student, course_repo):
    """ A section with a rubric of its own has its levels and criteria """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    support.enroll(app, student, section_id)
    page = f'/section/{section_id}/student/{student.id}'
    client.login(professor)
    assert apply_concepts_rubric(client, page).status_code == 302
    assert client.post_json(f'{page}/concept/addition', { 'criteria': [10, 5] }).status_code == 200
    chart = figures(client.get(page))['mastery']
    assert rows(chart)[-1] == ['0.5', '0', '0', '0.5', '1']
    assert re.findall(r'<th scope="?colgroup"?[^>]*>([^<]*)', chart) == ['All', 'Half']

# Who sees them ------------------------------------------------------------------------------------

def test_who_sees_the_charts(client, professor, admin, student, progress):
    """ The student sees both charts in their page, and the one of the concepts in the course page,
    and the professor both in the Profile tab. Nobody else sees them in the page of the student,
    not even administrators, since they tell the grades (test_user_page.py checks who opens it) """
    page = f'/section/{progress[0]}/student/{student.id}'
    both = { 'mastery', 'grade_history' }
    for viewer, url, charts in ((student, f'/user/{student.id}', both), (professor, page, both),
            (student, '/course/CI0112', { 'mastery' }), (professor, '/course/CI0112', set()),
            (professor, f'/course/CI0112?section={progress[0]}', set()),
            (professor, f'/user/{student.id}', set()), (admin, f'/user/{student.id}', set())):
        client.login(viewer)
        assert set(figures(client.get(url))) == charts, (viewer.username, url)

def test_nothing_to_show(client, professor, student, course_repo):
    """ The pages have no charts before the first grade and assessment """
    assert course_repo
    section_id = support.add_section(app, **support.TERM_SECTION)
    support.enroll(app, student, section_id)
    client.login(student)
    for url in ('/course/CI0112', f'/user/{student.id}'):
        response = client.get(url)
        assert not figures(response) and 'Progress in the' not in response.text
    client.login(professor)
    response = client.get(f'/section/{section_id}/student/{student.id}')
    assert not figures(response) and 'Progress in the section' not in response.text

def test_sections_of_the_page_of_the_student(client, student, progress):
    """ The page of the student has the charts of each section, with patterns of their own, and
    the ones of another section with only grades """
    assert progress
    other = support.add_section(app, **{ **support.OPEN_SECTION })
    support.enroll(app, student, other)
    add_grade(student, 100, 80, support.OPEN_CODE, evaluation='echo')
    with app.app_context():
        db.session.add(Progress(user_id=student.id, course='CI0112',
            section_code=support.OPEN_CODE, evaluation='sum', grade=80))
        db.session.commit()
    client.login(student)
    response = client.get(f'/user/{student.id}')
    assert sorted(match[1] for match in FIGURE.finditer(response.text)) == ['grade_history',
        'grade_history', 'mastery']
    ids = re.findall(r'<pattern id="?([^" >]+)', response.text)
    assert len(ids) == len(set(ids)) == 3
