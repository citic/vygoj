""" The curriculum of a study plan (degrees/plan_course.py) in the page of its academic unit, and
the requests that add, change, move, and delete its courses, for administrators and who heads the
unit, or a unit that contains it. See "Curriculum of a study plan" in design/readme.adoc """
import collections

import flask
from flask_babel import gettext

from activity_log import log_event
from data_table import fold
from db import db
from degrees.course_links import course_links
from degrees.degree import StudyPlan
from degrees.degree_change import changed_values, find_for_change, refuse, refuse_form
from degrees.plan_course import (MAX_COURSE_NAME_LENGTH, MAX_CREDITS, MAX_PLAN_COURSES, MAX_TERMS,
    InstitutionCourse, PlanCourse, PlanTerm, delete_unused_courses, is_slot, plan_terms)
from degrees.plan_course_form import PlanCourseForm
from degrees.requisites import rename_requisite
from forms import clean_line
from units.academic_unit import MAX_NAME_LENGTH, AcademicUnit
from units.unit_access import UnitAccess
from units.unit_search import search_units, units_json

# Most courses that a search answers
MAX_FOUND = 10

def curriculum_of(plan: StudyPlan) -> dict:
    """ Return what the page shows of the curriculum of the plan (curriculum.html): its terms, and
    an empty one after them, where the user adds courses; the credits of the plan, and the ones of
    each unit that teaches its courses; the links between its courses (CourseLinks); and the form of
    a course, empty """
    terms = plan_terms(plan)
    items = [item for term in terms for item in term.courses]
    if len(terms) < MAX_TERMS:
        terms = [*terms, PlanTerm(len(terms) + 1, [])]
    return { 'plan': plan, 'terms': terms, 'credits': sum(item.credits for item in items),
        'has_courses': bool(items), 'unit_credits': unit_credits(plan.unit, items),
        'links': course_links(terms),
        'max_credits': MAX_CREDITS, 'form': PlanCourseForm(len(terms), formdata=None) }

def unit_credits(own_unit: AcademicUnit, items: list) -> list:
    """ Return the units that teach the courses of a plan with their credits, as [(unit, credits)]:
    first the one of the plan, and then from the one with the most credits """
    credits_of = collections.Counter()
    for item in items:
        credits_of[item.teaching_unit] += item.credits
    return sorted(credits_of.items(), key=lambda pair: (pair[0] is not own_unit, -pair[1],
        fold(pair[0].name)))

class CurriculumController:
    """ Changes the courses of a study plan. Each change answers the whole curriculum again """

    @staticmethod
    def add_course(plan_id: int):
        """ Add a course to the plan of the given id, at the end of a term """
        plan, access = find_for_change(StudyPlan, plan_id)
        if len(plan.courses) >= MAX_PLAN_COURSES:
            return refuse({ 'code': gettext('A study plan has at most %(count)d courses.',
                count=MAX_PLAN_COURSES) })
        return CurriculumController.save(plan, PlanCourse(plan_id=plan.id), access)

    @staticmethod
    def edit_course(item_id: int):
        """ Change the course of a plan of the given id """
        item, access = find_for_change(PlanCourse, item_id)
        return CurriculumController.save(item.plan, item, access)

    @staticmethod
    def move_course(item_id: int):
        """ Move the course of the given id to a term and a position in it (from 0), where the
        user dropped it """
        item, _ = find_for_change(PlanCourse, item_id)
        terms = curriculum_of(item.plan)['terms']
        term, position = (flask.request.form.get(name, type=int) for name in ('term', 'position'))
        if term is None or position is None or not 0 < term <= len(terms) or position < 0:
            flask.abort(400)
        old_values = item.values()
        courses = [other for other in terms[term - 1].courses if other is not item]
        old_order = terms[term - 1].courses
        courses.insert(position, item)
        item.term = term
        for index, other in enumerate(courses):
            other.position = index
        db.session.commit()
        if courses != old_order:
            log_event('plan_course', { 'action': 'move', 'plan_course_id': item.id,
                'code': item.code, 'position': courses.index(item),
                'changes': changed_values(old_values, item.values()) })
        return CurriculumController.answer(item.plan)

    @staticmethod
    def delete_course(item_id: int):
        """ Delete the course of the given id from its plan """
        item, _ = find_for_change(PlanCourse, item_id)
        plan, values = item.plan, item.values()
        db.session.delete(item)
        delete_unused_courses(plan.degree.institution_id)
        db.session.commit()
        log_event('plan_course', { 'action': 'delete', 'plan_course_id': item_id,
            'plan_id': plan.id, **values })
        return CurriculumController.answer(plan)

    @staticmethod
    def save(plan: StudyPlan, item: PlanCourse, access: UnitAccess):
        """ Store the data of the form in the course of the plan, new or not, and answer the
        curriculum, or the errors of the form """
        terms = curriculum_of(plan)['terms']
        form = PlanCourseForm(len(terms))
        if form.validate_on_submit():
            form.check(plan, item, access)
        if form.errors:
            return refuse_form(form)
        is_new, old_values = item.id is None, None if item.id is None else item.values()
        if item.term != form.term.data:
            item.term = form.term.data
            item.position = 1 + max((other.position for other in terms[item.term - 1].courses),
                default=-1)
        item.credits = form.credits.data
        item.requisites, item.corequisites = form.requisites.data, form.corequisites.data
        CurriculumController.set_course(plan, item, form, access)
        db.session.add(item)
        if not is_new:
            CurriculumController.rename_requisites(plan, item, old_values['code'])
        delete_unused_courses(plan.degree.institution_id)
        db.session.commit()
        if is_new:
            log_event('plan_course', { 'action': 'add', 'plan_course_id': item.id,
                'plan_id': plan.id, **item.values() })
        elif changes := changed_values(old_values, item.values()):
            log_event('plan_course', { 'action': 'update', 'plan_course_id': item.id,
                'changes': changes })
        return CurriculumController.answer(plan)

    @staticmethod
    def set_course(plan: StudyPlan, item: PlanCourse, form: PlanCourseForm, access: UnitAccess):
        """ Give the course of the plan the code, name, and unit of the valid form: the ones of a
        slot, or the course of the institution that has the code, which takes the name and unit, or
        a new one """
        code, name, unit_id = form.code.data, form.name.data, form.unit_id.data
        if is_slot(code):
            item.course = None
            item.slot_code, item.slot_name, item.slot_unit_id = code, name, unit_id
            return
        institution_id = plan.degree.institution_id
        course = InstitutionCourse.with_code(institution_id, code)
        if course is None:
            course = InstitutionCourse(institution_id=institution_id, code=code, name=name,
                unit_id=unit_id)
            db.session.add(course)
        elif form.renames(item, course):
            course.name, course.unit_id = name or course.name, unit_id
            # Only its own form changes the case of the letters of its code
            if item.course is course and code != course.code and course.may_change(access):
                course.code = code
        item.course = course
        item.slot_code, item.slot_name, item.slot_unit_id = '', '', None

    @staticmethod
    def rename_requisites(plan: StudyPlan, changed: PlanCourse, old_code: str):
        """ Give the new code of a course of the plan to the requisites of the others that have the
        old one, unless another course of the plan has it, e.g. a slot that is several times """
        others = [item for item in plan.courses if item is not changed]
        if old_code == changed.code or any(item.code == old_code for item in others):
            return
        for item in others:
            item.requisites = rename_requisite(item.requisites, old_code, changed.code)
            item.corequisites = rename_requisite(item.corequisites, old_code, changed.code)

    @staticmethod
    def answer(plan: StudyPlan):
        """ Answer the curriculum of the plan, which takes the place of the one of the page """
        return flask.render_template('curriculum.html', it=curriculum_of(plan))

    @staticmethod
    def find_courses(unit_id: int):
        """ Answer the courses of the institution of the unit that have every word of the text of
        the URL (?q=...) in their code or name, without regard to case nor accents, as JSON:
        {courses: [{code, name, unit_id, unit, credits}], more}. The credits are the ones of the
        last plan that got the course """
        unit = CurriculumController.find_unit(unit_id)
        text = fold(clean_line(flask.request.args.get('q', ''))[:MAX_COURSE_NAME_LENGTH])
        words = text.split()
        courses = db.session.scalars(db.select(InstitutionCourse).where(
            InstitutionCourse.institution_id == unit.institution().id)
            .order_by(InstitutionCourse.code)).all()
        found = [course for course in courses
            if words and all(word in fold(f'{course.code} {course.name}') for word in words)]
        # First the ones whose code starts with the text. The sort is stable
        found.sort(key=lambda course: not fold(course.code).startswith(text))
        courses = found[:MAX_FOUND]
        # The last row of each course wins
        credits_of = dict(db.session.execute(db.select(PlanCourse.course_id, PlanCourse.credits)
            .where(PlanCourse.course_id.in_([course.id for course in courses]))
            .order_by(PlanCourse.id)).all())
        return flask.jsonify(more=len(found) > MAX_FOUND, courses=[{ 'code': course.code,
            'name': course.name, 'unit_id': course.unit_id, 'unit': course.unit.full_name(),
            'credits': credits_of[course.id] } for course in courses])

    @staticmethod
    def find_units(unit_id: int):
        """ Answer the units of the institution of the unit, also the institution itself, that the
        text of the URL (?q=...) finds, any of which may teach a course, as units_json() """
        unit = CurriculumController.find_unit(unit_id)
        text = clean_line(flask.request.args.get('q', ''))[:MAX_NAME_LENGTH]
        return units_json(search_units(unit.institution(), text, with_institution=True))

    @staticmethod
    def find_unit(unit_id: int) -> AcademicUnit:
        """ Return the unit of the given id, whose degrees the user manages, or stop the request
        with 404 or 403 """
        access = UnitAccess()
        unit = AcademicUnit.find(unit_id)
        if unit is None:
            flask.abort(404)
        access.require(access.may_add(unit))
        return unit
