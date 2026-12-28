""" How a student did in the concepts that their course takes from the courses that it requires
(#239), e.g. in the loops of Programación I for the professor of Programación II, who opens it in
the side panel of the page of the student from the concepts that the course reassesses, and from
the prerequisites that it does not assess. The assessments of each course are apart: these ones are
read only, and change neither the grade nor the suggestions of this one.

A course only requires courses of its repo, but the assessments keep the name of their course, and
the repo of a professor may be a copy of the one of another, whose courses have the same names. So
only the sections that the logged professor, who teaches this one, teaches count (sections()),
not the ones of the other professors of this section. The notes of the
assessments never leave the server from here: they are in the page of the student in that section.
See "Assessment of concepts" in design/readme.adoc """
import functools

import flask
from flask_babel import format_date

from courses.concept_assessment import ConceptAssessment, ConceptRecord, grade_view
from courses.concept_map import ConceptMap
from courses.course_section import CourseSection, Enrollment, section_code
from courses.rubric import concepts_rubric
from courses.section_calendar import time_zone
from courses.student_review import StudentReview
from courses.student_tasks import rubric_view, value_view
from users import User

class RequisiteAssessments:
    """ The assessments of a student in the sections of the courses that their course requires, for
    the professor of both """

    def __init__(self, review: StudentReview):
        """ The ones of the student of the review, for the concepts of the version of the course of
        their section """
        self.review = review
        self.concept_map = review.course.concept_map or ConceptMap()

    @functools.cached_property
    def sections(self) -> dict:
        """ The sections of the required courses that the professor of this one teaches, as {(name
        of the course, code of the section): CourseSection} """
        names = { course.name for courses in self.concept_map.assessed_in.values()
            for course in courses }
        sections = CourseSection.taught_by(User.logged_id(), sorted(names))
        return { (section.course_name, section_code(section)): section for section in sections }

    def course_names(self, code: str) -> list:
        """ Return the names of the required courses that assess the concept of the given code """
        return [course.name for course in self.concept_map.assessed_in.get(code, ())]

    @functools.cached_property
    def concepts(self) -> set:
        """ The codes of the concepts with assessments to show """
        if not self.concept_map.assessed_in or not self.sections:
            return set()
        names = sorted({ name for name, _ in self.sections })
        return { concept for course, section, concept
            in ConceptAssessment.assessed_concepts(self.review.student.id, names)
            if (course, section) in self.sections and course in self.course_names(concept) }

    def url(self, code: str) -> str | None:
        """ Return the URL of the assessments of the concept of the given code for the side panel,
        or None if there are none """
        if code not in self.concepts:
            return None
        return flask.url_for('get_requisite_assessments', section_id=self.review.section.id,
            user_id=self.review.student.id, concept=code)

    def view(self, code: str) -> list:
        """ Return the assessments of the concept of the given code for the panel
        (section_view()), a view for each section where the student got some, the ones with the last
        assessment first """
        records = ConceptAssessment.of_concept(self.review.student.id, self.course_names(code),
            code)
        found = [(self.sections[key], record) for key, record in records.items()
            if key in self.sections]
        found.sort(key=lambda item: item[1].latest().created, reverse=True)
        titles = { course.name: course.title for course
            in self.concept_map.assessed_in.get(code, ()) }
        enrolled = { section.id for section in Enrollment.sections_of(self.review.student.id) }
        return [{ 'title': titles[section.course_name], 'section': section,
            **self.section_view(section, record),
            'url': self.student_url(section, code) if section.id in enrolled else None }
            for section, record in found]

    @staticmethod
    def section_view(section: CourseSection, record: ConceptRecord) -> dict:
        """ Return the assessments of a concept in a section for the panel, with the rubric of its
        concepts: the date of the last one, the achievement, the last value of each criterion with
        its level (value_view()), and the earlier ones, the last ones first, with the achievement
        that the concept had after each one """
        rubric = concepts_rubric(section.assessment_scheme)
        values = record.last_values()
        steps = [{ **date_view(assessment), 'achievement': grade_view(ConceptRecord(
            record.assessments[:position + 1]).achievement(rubric)) }
            for position, assessment in enumerate(record.assessments)]
        return { **steps[-1], 'earlier': steps[-2::-1],
            'criteria': [{ 'name': view['name'], 'weight': view['weight'],
                **value_view(criterion.scale, values[position][0] if position in values else None) }
                for position, (view, criterion)
                in enumerate(zip(rubric_view(rubric)['criteria'], rubric.criteria))] }

    def student_url(self, section: CourseSection, code: str) -> str:
        """ Return the URL of the concept in the page of the student in another section, which only
        opens for the students who are enrolled in it now """
        return flask.url_for('get_section_student', section_id=section.id,
            user_id=self.review.student.id, _anchor=f'concept={code}')

def date_view(assessment: ConceptAssessment) -> dict:
    """ Return the date of the assessment for the panel, in the time zone of the sections: its ISO
    text, and as the language of the user writes it """
    day = assessment.created.astimezone(time_zone()).date()
    return { 'day': day.isoformat(), 'date': format_date(day, 'medium') }
