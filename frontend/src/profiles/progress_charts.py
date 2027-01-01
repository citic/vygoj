""" The charts of the progress of a student in a section over its weeks (#226), which the student
sees in their page and in the Concepts tab of the course page, and their professor in the Profile
tab of the page of the student:

- MasteryChart: how many concepts of the course the student masters. Each concept counts 1, shared
  by the criteria of the rubric of the section by their weights, e.g. 0.3 for explaining it, 0.4
  for applying it, and 0.3 for transferring it. The share of a criterion goes to the area of the
  level that the student has in it: its color is the level, from the highest one, at the bottom,
  and its pattern is the criterion. So the highest level goes up while the student needs less help,
  and it fills the chart when they master the whole course.
- GradeChart: the grade of the student in the section, and what each component of its assessment
  scheme adds to it, its grade by its weight.

Both show each week with the version of the course, the rubric, and the weights of now, so they end
in what the page of the course tells, and a change of the professor makes no steps in them. The
values of the past come from the dates of the assessments of the concepts and from the history of
the grades (courses/grade_history.py). See "Progress of a student" in design/readme.adoc """
import typing

from flask_babel import format_decimal, gettext

from courses.concept_assessment import ConceptRecord
from courses.course_section import CourseSection, section_code
from courses.grade_history import StudentHistory
from courses.rubric import Rubric
from courses.section_breakdown import section_scheme
from courses.section_calendar import local_date
from courses.section_grade import component_weights
from courses.student_concepts import StudentConcepts
from courses.student_tasks import StudentTasks
from profiles.area_chart import AreaChart, Series, number_text, week_moments
from profiles.week_chart import shown_weeks, tick_step

# Colors of the levels and patterns of the criteria that charts.css has. The rubrics with more of
# them have a chart with only the achievement
MAX_LEVELS, MAX_CRITERIA = 4, 4
# Colors of the components that charts.css has
MAX_COLORS = 8
# Distance between the lines of the axis of the grade, a percentage, and most lines above 0 of the
# one of the concepts
GRADE_STEP, MAX_CONCEPT_TICKS = 20, 5

class ProgressCharts(typing.NamedTuple):
    """ The charts of a student in a section, None for the ones that have nothing to show """
    mastery: 'MasteryChart | None'
    grade: 'GradeChart | None'

def records_until(records: dict, day) -> dict:
    """ Return the assessments of the concepts of a student ({concept code: ConceptRecord}) that
    they had at the end of the day, or all of them without it """
    if day is None:
        return records
    return { code: ConceptRecord([assessment for assessment in record.assessments
        if local_date(assessment.created) <= day]) for code, record in records.items() }

def first_assessment(records: dict):
    """ Return the day of the first assessment of the concepts of a student, or None """
    return min((local_date(assessment.created) for record in records.values()
        for assessment in record.assessments), default=None)

# Concepts -----------------------------------------------------------------------------------------

class MasteryChart(AreaChart):
    """ How many concepts of the course a student masters, by level and criterion """

    def __init__(self, starts: list, concepts: StudentConcepts):
        """ The chart of the given concepts of a student, with their assessments, in the weeks that
        start in the given days """
        self.concepts = concepts
        self.cells = level_cells(concepts.rubric)
        self.count = len(concepts.concept_map.concepts)
        points = [(position, self.shares(records_until(concepts.records, day)))
            for position, day in week_moments(starts)]
        super().__init__(starts, [series for series, _, _ in self.cells]
            or [Series(gettext('Achievement'), 'color1')], points, self.count)

    def shares(self, records: dict) -> list:
        """ Return the number of concepts in each area of the chart, with the given records """
        rubric = self.concepts.rubric
        found = [records[code] for code in self.concepts.concept_map.concepts if code in records]
        if not self.cells:
            return [sum(record.achievement(rubric) or 0 for record in found) / 100]
        totals = { (level.position, position): 0.0 for _, level, position in self.cells }
        for record in found:
            for position, (value, _) in record.last_values().items():
                # A new section with the code of a deleted one may have values of another rubric
                if position >= len(rubric.criteria):
                    continue
                criterion = rubric.criteria[position]
                key = (getattr(criterion.scale.level_of(value), 'position', None), position)
                if key in totals:
                    totals[key] += criterion.weight / 100
        return list(totals.values())

    def values(self) -> list:
        """ Return the values of the lines of the vertical axis: round numbers, and the number of
        concepts of the course, without the ones too close to it """
        step = tick_step(self.count, MAX_CONCEPT_TICKS)
        return [*(value for value in range(0, self.count, step)
            if self.count - value > step / 2), self.count]

    def shared_text(self) -> str:
        """ Return how much of a concept each criterion counts, e.g. Explains 0.3, Applies 0.4 """
        rubric = self.concepts.rubric
        return ', '.join(f'{rubric.shown(criterion.name)} {format_decimal(criterion.weight / 100)}'
            for criterion in rubric.criteria if criterion.weight)

    def summary(self, date: str, values: list) -> str:
        """ Return how many concepts the student had in the week at each level """
        levels = {}
        for series, value in zip(self.series, values):
            name = series.group or series.name
            levels[name] = levels.get(name, 0) + value
        texts = ', '.join(f'{name}: {number_text(value)}' for name, value in levels.items())
        return (gettext('Week of %(date)s', date=date) + f'. {texts}. '
            + gettext('Total: %(total)s of %(count)s concepts', total=number_text(sum(values)),
                count=self.count))

def level_cells(rubric: Rubric) -> list:
    """ Return the areas of the chart of the concepts for the rubric, as [(Series, ScaleLevel,
    position of the criterion)]: the levels of its scale from the highest one, without the one
    that achieves nothing, and in each one the criteria that weigh. Return none if the rubric
    does not fit in it: its criteria have several scales, or there are too many of them or of
    levels """
    scales = rubric.scales()
    criteria = [(position, criterion) for position, criterion in enumerate(rubric.criteria)
        if criterion.weight]
    if len(scales) != 1 or not 0 < len(criteria) <= MAX_CRITERIA:
        return []
    levels = [level for level in reversed(scales[0].levels) if level.value > 0]
    if len(levels) > MAX_LEVELS:
        return []
    return [(Series(rubric.shown(criterion.name), f'color{number}', f'pattern{place}',
        scales[0].shown(level.name)), level, position)
        for number, level in enumerate(levels, 1)
        for place, (position, criterion) in enumerate(criteria, 1)]

def mastery_chart(section: CourseSection, concepts: StudentConcepts) -> MasteryChart | None:
    """ Return the chart of the concepts of a student of the section, or None if the course has no
    concepts, nobody assessed them yet, or the section did not start """
    if not concepts.has_concepts():
        return None
    chart = MasteryChart(shown_weeks(section, first_assessment(concepts.records)), concepts)
    return None if chart.is_empty() else chart

# Grade --------------------------------------------------------------------------------------------

class GradeChart(AreaChart):
    """ The grade of a student in a section, and what each component adds to it """

    def values(self) -> list:
        """ Return the values of the lines of the vertical axis, percentages """
        return list(range(0, self.top + 1, GRADE_STEP))

    def summary(self, date: str, values: list) -> str:
        """ Return the grade of the student in the week, and what each component added to it """
        texts = ', '.join(f'{series.name}: {number_text(value)}'
            for series, value in zip(self.series, values))
        return (gettext('Week of %(date)s', date=date) + '. '
            + gettext('Grade: %(grade)s', grade=number_text(sum(values))) + f' ({texts})')

class SectionGrades:
    """ The grades of a student in the components of the assessment scheme of their section, now
    and in the past """

    def __init__(self, section: CourseSection, concepts: StudentConcepts, tasks: StudentTasks,
            grades: dict, material_weights: dict):
        """ Take the grades of now, as the ones of the page of the course: the concepts and the
        tasks of the student, their grades in the problems and pages, {name: grade}, and the
        weights of these ones, {name: weight} """
        self.scheme = section_scheme(section)
        self.code = section_code(section)
        self.concepts = concepts
        self.now = (grades, tasks.grades)
        self.material_weights = material_weights

    def contributions(self, history: StudentHistory, day) -> dict:
        """ Return what each component added to the grade of the section at the end of the day, or
        now without it, {key: points}, whose sum is the grade """
        evaluations, scores = self.now if day is None else history.until(day)
        course, weights = self.concepts.course, self.scheme.component_weights()
        concepts = StudentConcepts(course, None, self.code, self.concepts.rubric,
            records_until(self.concepts.records, day))
        tasks = StudentTasks(self.scheme, None, course.name, self.code, scores)
        components, _ = concepts.component_grades(evaluations, self.material_weights, weights,
            tasks.component_grades())
        return { key: components[key] * weight / 100
            for key, weight in component_weights(components, weights).items() }

def component_series(keys: list, names: dict) -> list:
    """ Return the areas of the components of the given keys, with the names of the ones that the
    professor added. The components beyond the colors share the last area """
    names = { 'exercises': gettext('Exercises'), 'concepts': gettext('Concepts'), **names }
    texts = [names[key] for key in keys]
    if len(texts) > MAX_COLORS:
        texts[MAX_COLORS - 1:] = [gettext('Others')]
    return [Series(name, f'color{number}') for number, name in enumerate(texts, 1)]

def area_values(contributions: dict) -> list:
    """ Return the value of each area of component_series() """
    values = list(contributions.values())
    if len(values) > MAX_COLORS:
        values[MAX_COLORS - 1:] = [sum(values[MAX_COLORS - 1:])]
    return values

def grade_chart(section: CourseSection, user_id: int, grades: SectionGrades) -> GradeChart | None:
    """ Return the chart of the grade of the user of the given id in the section, or None if they
    have no grades, or the section did not start """
    scheme, course = grades.scheme, grades.concepts.course
    history = StudentHistory.of_student(user_id, course.name, grades.code,
        [component.id for component in scheme.task_components()])
    days = [day for day in (history.first_day(), first_assessment(grades.concepts.records)) if day]
    starts = shown_weeks(section, min(days, default=None))
    points = [(position, grades.contributions(history, day))
        for position, day in week_moments(starts)]
    if not points or not points[-1][1]:
        return None
    # The components are the ones of now in every week, since so are the course and the scheme
    chart = GradeChart(starts, component_series(list(points[-1][1]), scheme.component_names()),
        [(position, area_values(values)) for position, values in points], 100)
    return None if chart.is_empty() else chart

def progress_charts(section: CourseSection, user_id: int, grades: SectionGrades) -> ProgressCharts:
    """ Return the charts of the user of the given id, a student of the section, from their grades
    of now """
    return ProgressCharts(mastery_chart(section, grades.concepts),
        grade_chart(section, user_id, grades))
