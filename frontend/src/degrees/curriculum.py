""" The curriculum of a study plan as the page of its academic unit shows it: the courses that the
students of an emphasis take, by terms, and the electives that they may choose. Without an emphasis
it has only the courses that are common to all of them, which are all the ones of a plan without
emphases. See "Curriculum of a study plan" in design/readme.adoc """
import collections
import datetime

import flask
from sqlalchemy.orm import joinedload, selectinload

from courses.section_calendar import today
from data_table import fold
from db import db
from degrees.course_links import LinkFinder
from degrees.degree import StudyPlan
from degrees.plan_course import (ELECTIVES, MAX_CREDITS, MAX_TERMS, InstitutionCourse, PlanCourse,
    PlanTerm)
from degrees.plan_coordinator_form import PlanCoordinatorForm
from degrees.plan_course_form import PlanCourseForm
from degrees.plan_emphasis import EmphasisForm, PlanEmphasis
from degrees.service_courses import career_courses
from outlines.course_outline import CourseOutline
from units.academic_unit import AcademicUnit

class Curriculum:
    """ The courses of a study plan in one of its emphases, or the common ones """
    # Every course of the plan, by their terms and positions, the electives at the end
    plan_items: list
    # The ones of the emphasis, with the common ones
    items: list
    # The terms of the plan (PlanTerm) with the courses of items, from the first one to the last
    # one of the plan with courses, also the ones without courses between them
    terms: list
    # The courses of items without a term, by their codes
    electives: list

    def __init__(self, plan: StudyPlan, emphasis: PlanEmphasis | None = None):
        self.plan, self.emphasis = plan, emphasis
        self.plan_items = db.session.scalars(db.select(PlanCourse)
            .where(PlanCourse.plan_id == plan.id)
            .options(joinedload(PlanCourse.course).joinedload(InstitutionCourse.unit),
                joinedload(PlanCourse.slot_unit), selectinload(PlanCourse.emphases))
            .order_by(PlanCourse.term, PlanCourse.position, PlanCourse.id)).all()
        self.items = [item for item in self.plan_items if item.is_in(emphasis)]
        last_term = max((item.term for item in self.plan_items if item.term), default=0)
        self.terms = [PlanTerm(plan, number, [item for item in self.items if item.term == number])
            for number in range(1, last_term + 1)]
        self.electives = sorted((item for item in self.items if item.term is None),
            key=lambda item: fold(item.code))

    @staticmethod
    def chosen(plan: StudyPlan) -> 'Curriculum':
        """ Return the curriculum of the plan in the emphasis that the URL chooses
        (chosen_emphasis()) """
        return Curriculum(plan, chosen_emphasis(plan))

    @property
    def term_count(self) -> int:
        """ The number of terms where a course may be: the ones of the plan, and the next one """
        return min(len(self.terms) + 1, MAX_TERMS)

    def view(self, can_edit: bool, date: datetime.date | None = None) -> dict:
        """ Return what the page shows (curriculum_macros.html): the terms and the electives; the
        credits of the terms, the ones of their courses that are not common, and the ones of each
        unit that teaches their courses; the links between the courses (CourseLinks); the ids of the
        units of the plan, in the order of their colors; the emphases; and the addresses of the
        outlines of the courses that are in force on the date (today by default), or will be. A
        plan of service courses also has the careers that have them (CareerCourse). Who changes the
        plan also gets an empty term after the others, where they add courses, and the forms,
        empty """
        taken = [item for term in self.terms for item in term.courses]
        own_unit = self.plan.unit
        view = { 'plan': self.plan, 'emphasis': self.emphasis, 'emphases': self.emphases(),
            'can_edit': can_edit, 'terms': self.terms,
            'electives': PlanTerm(self.plan, ELECTIVES, self.electives),
            'has_courses': bool(self.plan_items), 'credits': sum(item.credits for item in taken),
            'emphasis_credits': sum(item.credits for item in taken if item.emphases),
            'unit_credits': unit_credits(own_unit, taken),
            'unit_ids': list(dict.fromkeys([own_unit.id, *(item.teaching_unit.id
                for item in sorted(self.plan_items, key=lambda item: item.id))])),
            'links': LinkFinder(self).all_links(), 'outlines': self.outline_urls(date or today()) }
        if self.plan.is_service:
            view['careers'] = career_courses([item.course for item in self.plan_items])
        if can_edit:
            view.update(max_credits=MAX_CREDITS, emphasis_form=EmphasisForm(formdata=None),
                coordinator_form=PlanCoordinatorForm(formdata=None),
                form=PlanCourseForm(self.plan, self.term_count, formdata=None),
                terms=[*self.terms, PlanTerm(self.plan, len(self.terms) + 1, [])][:self.term_count])
        return view

    def emphases(self) -> list:
        """ Return the emphases of the plan with their coordinators, in order """
        return db.session.scalars(db.select(PlanEmphasis)
            .where(PlanEmphasis.plan_id == self.plan.id).order_by(PlanEmphasis.id)
            .options(joinedload(PlanEmphasis.coordinator))).all()

    def outline_urls(self, date: datetime.date) -> dict:
        """ Return the addresses of the published outlines of the courses on the date
        (CourseOutline.shown()), {course id: URL}, with their data in this plan """
        outlines = CourseOutline.shown([item.course_id for item in self.items if item.course_id],
            date)
        return { course_id: flask.url_for('get_outline', outline_id=outline.id, plan=self.plan.id)
            for course_id, outline in outlines.items() }

    def answer(self):
        """ Answer the curriculum, which takes the place of the one of the page after a change """
        return flask.render_template('curriculum.html', it=self.view(can_edit=True))

def chosen_emphasis(plan: StudyPlan) -> PlanEmphasis | None:
    """ Return the emphasis of the plan that the URL chooses (?emphasis=<id>), None without one, or
    stop the request with 404 if the plan does not have it """
    if 'emphasis' not in flask.request.args:
        return None
    emphasis = PlanEmphasis.find(flask.request.args.get('emphasis', type=int))
    if emphasis is None or emphasis.plan_id != plan.id:
        flask.abort(404)
    return emphasis

def unit_credits(own_unit: AcademicUnit, items: list) -> list:
    """ Return the units that teach the courses with their credits, as [(unit, credits)]: first the
    one of the plan, and then from the one with the most credits """
    credits_of = collections.Counter()
    for item in items:
        credits_of[item.teaching_unit] += item.credits
    return sorted(credits_of.items(), key=lambda pair: (pair[0] is not own_unit, -pair[1],
        fold(pair[0].name)))
