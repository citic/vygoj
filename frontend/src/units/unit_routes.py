""" The routes of the public pages of the academic units and institutions, and of the ones where
administrators, and the heads of the units, manage the units (units/unit_controller.py), their
professors, their degrees, the study plans of these ones (degrees/), with their students
(students/), and their offers of courses (offers/), apart from main.py, which adds them to the
application (add_unit_routes()) """
import flask

from activity_log import log_visit
from degrees.curriculum_controller import CurriculumController
from degrees.degree import StudyPlan
from degrees.degree_controller import DegreeController
from degrees.emphasis_controller import EmphasisController
from degrees.plan_coordinator import PlanCoordinatorController
from degrees.plan_import_controller import PlanImportController
from menus.unit_visit import UnitVisit
from offers.coordinator_controller import CoordinatorController
from offers.degree_search import find_reservable_degrees
from offers.offer_controller import OfferController
from offers.offered_section_controller import OfferedSectionController
from offers.plan_offer import PlanOffer
from offers.professor_search import find_professors as find_professors_for
from offers.section_import_controller import SectionImportController
from outlines.curriculum_load_controller import CurriculumLoadController
from outlines.outline_controller import OutlineController
from students.student_controller import StudentController
from students.student_import_controller import StudentImportController
from units.calendar_controller import CalendarController
from units.head_search import HeadController
from units.import_controller import ImportController
from units.professor_controller import ProfessorController
from units.request_controller import RequestController
from units.unit_controller import UnitController
from units.unit_page import UnitPageController
from units.unit_sections import UnitSectionController

# The routes of this module, as (rule, function, methods)
ROUTES = []

def route(rule: str, methods: tuple = ('GET',)):
    """ Decorate the function that answers the requests of the rule, as app.route() does. A
    blueprint would put its name before the ones of the functions in every url_for() """
    def add(function):
        ROUTES.append((rule, function, methods))
        return function
    return add

def add_unit_routes(app: flask.Flask):
    """ Add the routes of this module to the application """
    for rule, function, methods in ROUTES:
        app.add_url_rule(rule, view_func=function, methods=methods)

# Institutions and units ---------------------------------------------------------------------------

@route('/institutions')
def get_institutions():
    """ User or visitor asked for the list of institutions, which administrators manage """
    log_visit()
    return UnitController.get_institutions()

@route('/admin/institutions/new', methods=['GET', 'POST'])
def add_institution():
    """ Administrator asked for the form of a new institution, or sent it """
    return UnitController.add_unit()

@route('/admin/institutions/import', methods=['POST'])
def import_institutions():
    """ Administrator sent a file with institutions and their units, or confirmed it """
    return ImportController.import_units()

@route('/institutions/request', methods=['GET', 'POST'])
def request_institution():
    """ Professor asked for the form that asks for an institution of their own, or sent it """
    return RequestController.edit()

@route('/institutions/request/discard', methods=['POST'])
def discard_institution_request():
    """ Professor discards their request of an institution """
    return RequestController.discard()

@route('/admin/institution-requests/<int:request_id>')
def review_institution_request(request_id):
    """ Administrator asked for a pending request of an institution """
    log_visit()
    return RequestController.review(request_id)

@route('/admin/institution-requests/<int:request_id>/accept', methods=['POST'])
def accept_institution_request(request_id):
    """ Administrator accepts a request of an institution """
    return RequestController.accept(request_id)

@route('/admin/institution-requests/<int:request_id>/reject', methods=['POST'])
def reject_institution_request(request_id):
    """ Administrator rejects a request of an institution """
    return RequestController.reject(request_id)

@route('/admin/institutions/<int:unit_id>/import', methods=['POST'])
def import_units(unit_id):
    """ Administrator, or the head of an institution, sent a file with its units, or confirmed
    it """
    return ImportController.import_units(unit_id)

@route('/institutions/<int:unit_id>')
def get_institution(unit_id):
    """ User or visitor asked for the units of an institution, which administrators and the heads
    of the units manage """
    log_visit()
    page = UnitController.get_institution(unit_id)
    UnitVisit.count(unit_id)
    return page

@route('/admin/institutions/<int:unit_id>/calendar', methods=['POST'])
def save_calendar(unit_id):
    """ Administrator, or the head of an institution, sent the form of its calendar, or confirmed
    it """
    return CalendarController.save(unit_id)

@route('/admin/units/heads')
def find_heads():
    """ The form of an academic unit asked for the users that may head it """
    return HeadController.find_heads()

@route('/unit/<int:unit_id>')
def get_unit(unit_id):
    """ Anybody, also a visitor, asked for the page of an academic unit, with its degrees, its
    offers of courses, and its professors """
    log_visit()
    page = UnitPageController.get_unit(unit_id)
    UnitVisit.count(unit_id)
    return page

@route('/unit/<int:unit_id>', methods=['POST'])
def edit_unit(unit_id):
    """ Administrator, the head of a unit that contains it, or the one of an institution, sent the
    form of the page of an academic unit """
    return UnitPageController.edit_unit(unit_id)

@route('/admin/units/<int:unit_id>/new', methods=['GET', 'POST'])
def add_unit(unit_id):
    """ Administrator, or the head of the given unit or of one that contains it, asked for the form
    of a new unit inside it, or sent it """
    return UnitController.add_unit(unit_id)

@route('/admin/units/<int:unit_id>/sections')
def get_unit_sections(unit_id):
    """ Administrator, or the head of the given unit or of one that contains it, asked for the
    sections that it offers """
    log_visit()
    return UnitSectionController.show(unit_id)

@route('/admin/units/<int:unit_id>/delete', methods=['POST'])
def delete_unit(unit_id):
    """ Administrator, or the head of a unit that contains it, removes an academic unit """
    return UnitController.delete_unit(unit_id)

# Professors of the units --------------------------------------------------------------------------

@route('/admin/units/<int:unit_id>/professors')
def find_professors(unit_id):
    """ The form of a new professor of a unit asked for the users that may be it """
    return ProfessorController.find_users(unit_id)

@route('/admin/units/<int:unit_id>/professors/new', methods=['POST'])
def add_professor(unit_id):
    """ Administrator, or the head of the given unit or of one that contains it, adds a professor
    to the unit """
    return ProfessorController.add_professor(unit_id)

@route('/admin/unit-professors/<int:professor_id>', methods=['POST'])
def edit_professor(professor_id):
    """ Administrator, or the head of their unit or of one that contains it, changes a professor of
    a unit """
    return ProfessorController.edit_professor(professor_id)

@route('/admin/unit-professors/<int:professor_id>/delete', methods=['POST'])
def delete_professor(professor_id):
    """ Administrator, or the head of their unit or of one that contains it, removes a professor
    from a unit """
    return ProfessorController.delete_professor(professor_id)

# Degrees and study plans --------------------------------------------------------------------------

@route('/admin/units/<int:unit_id>/degrees/new', methods=['POST'])
def add_degree(unit_id):
    """ Administrator, or the head of the given unit or of one that contains it, adds a degree to
    it """
    return DegreeController.add_degree(unit_id)

@route('/admin/degrees/<int:degree_id>', methods=['POST'])
def edit_degree(degree_id):
    """ Administrator, or the head of its unit or of one that contains it, changes a degree """
    return DegreeController.edit_degree(degree_id)

@route('/admin/degrees/<int:degree_id>/delete', methods=['POST'])
def delete_degree(degree_id):
    """ Administrator, or the head of its unit or of one that contains it, deletes a degree """
    return DegreeController.delete_degree(degree_id)

@route('/admin/degrees/<int:degree_id>/plans/new', methods=['POST'])
def add_plan(degree_id):
    """ Administrator, or the head of its unit or of one that contains it, adds a study plan to a
    degree """
    return DegreeController.add_plan(degree_id)

@route('/admin/units/<int:unit_id>/<any(service, complementary, free):level>-plans/new',
    methods=['POST'])
def add_unit_plan(unit_id, level):
    """ Administrator, or the head of the given unit or of one that contains it, adds a study plan
    to its service, complementary, or free courses """
    return DegreeController.add_unit_plan(unit_id, level)

@route('/admin/plans/<int:plan_id>', methods=['POST'])
def edit_plan(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, changes a study plan """
    return DegreeController.edit_plan(plan_id)

@route('/admin/plans/<int:plan_id>/copy', methods=['POST'])
def copy_plan(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, adds a study plan with
    the courses of another one """
    return DegreeController.copy_plan(plan_id)

@route('/admin/plans/<int:plan_id>/import', methods=['POST'])
def import_plan(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, sent a file with the
    courses of a study plan, or confirmed it """
    return PlanImportController.import_courses(plan_id)

@route('/admin/plans/<int:plan_id>/load', methods=['POST'])
def load_curriculum(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, chose the file with the
    curriculum of a study plan and the outlines of its courses, or confirmed it """
    return CurriculumLoadController.load(plan_id)

@route('/admin/plans/<int:plan_id>/outlines/publish', methods=['POST'])
def publish_outlines(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, publishes the chosen
    outlines of the courses of a study plan """
    return OutlineController.publish(plan_id)

@route('/admin/plans/<int:plan_id>/outlines/withdraw', methods=['POST'])
def withdraw_outline(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, withdraws a published
    outline of a course of a study plan """
    return OutlineController.withdraw(plan_id)

@route('/outline/<int:outline_id>')
def get_outline(outline_id):
    """ Anybody asked for the outline of a course, its official program """
    return OutlineController.get_outline(outline_id)

@route('/admin/plans/<int:plan_id>/delete', methods=['POST'])
def delete_plan(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, deletes a study plan """
    return DegreeController.delete_plan(plan_id)

@route('/admin/units/<int:unit_id>/courses')
def find_plan_courses(unit_id):
    """ The form of a course of a study plan asked for the courses of the institution that have the
    text that the user writes """
    return CurriculumController.find_courses(unit_id)

@route('/admin/units/<int:unit_id>/teaching-units')
def find_teaching_units(unit_id):
    """ The form of a course of a study plan asked for the units that may teach it """
    return CurriculumController.find_units(unit_id)

@route('/admin/plans/<int:plan_id>/courses/new', methods=['POST'])
def add_plan_course(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, adds a course to a study
    plan """
    return CurriculumController.add_course(plan_id)

@route('/admin/plan-courses/<int:item_id>', methods=['POST'])
def edit_plan_course(item_id):
    """ Administrator, or the head of its unit or of one that contains it, changes a course of a
    study plan """
    return CurriculumController.edit_course(item_id)

@route('/admin/plan-courses/<int:item_id>/move', methods=['POST'])
def move_plan_course(item_id):
    """ Administrator, or the head of its unit or of one that contains it, moves a course of a study
    plan to another place """
    return CurriculumController.move_course(item_id)

@route('/admin/plan-courses/<int:item_id>/delete', methods=['POST'])
def delete_plan_course(item_id):
    """ Administrator, or the head of its unit or of one that contains it, deletes a course from a
    study plan """
    return CurriculumController.delete_course(item_id)

@route('/admin/plans/<int:plan_id>/emphases/new', methods=['POST'])
def add_plan_emphasis(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, adds an emphasis to a
    study plan """
    return EmphasisController.add_emphasis(plan_id)

@route('/admin/plan-emphases/<int:emphasis_id>', methods=['POST'])
def edit_plan_emphasis(emphasis_id):
    """ Administrator, or the head of its unit or of one that contains it, changes the name of an
    emphasis of a study plan """
    return EmphasisController.edit_emphasis(emphasis_id)

@route('/admin/plan-emphases/<int:emphasis_id>/coordinator', methods=['POST'])
def name_emphasis_coordinator(emphasis_id):
    """ Administrator, or the head of its unit or of one that contains it, names who coordinates an
    emphasis of a study plan """
    return PlanCoordinatorController.name_of_emphasis(emphasis_id)

@route('/admin/plans/<int:plan_id>/coordinator', methods=['POST'])
def name_plan_coordinator(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, names who coordinates the
    courses that the emphases of a study plan share """
    return PlanCoordinatorController.name_of_plan(plan_id)

@route('/admin/plans/<int:plan_id>/professors')
def find_plan_professors(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, looks for who coordinates
    a part of a study plan """
    return find_professors_for(StudyPlan, plan_id)

@route('/admin/plan-emphases/<int:emphasis_id>/delete', methods=['POST'])
def delete_plan_emphasis(emphasis_id):
    """ Administrator, or the head of its unit or of one that contains it, deletes an emphasis of a
    study plan, with the courses that are only in it """
    return EmphasisController.delete_emphasis(emphasis_id)

# Students of the degrees --------------------------------------------------------------------------

@route('/admin/plans/<int:plan_id>/students/import', methods=['POST'])
def import_plan_students(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, sent a file with the
    students admitted to a study plan, or confirmed it """
    return StudentImportController.import_students(plan_id)

@route('/admin/plan-students/<int:plan_student_id>', methods=['POST'])
def edit_plan_student(plan_student_id):
    """ Administrator, or the head of the unit of their degree or of one that contains it, corrects
    the data of a student of a study plan """
    return StudentController.edit_student(plan_student_id)

@route('/admin/plan-students/<int:plan_student_id>/delete', methods=['POST'])
def delete_plan_student(plan_student_id):
    """ Administrator, or the head of the unit of their degree or of one that contains it, removes a
    student from a study plan """
    return StudentController.delete_student(plan_student_id)

# Offers of courses --------------------------------------------------------------------------------

@route('/admin/plans/<int:plan_id>/offers/new', methods=['POST'])
def add_offer(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, adds an offer of the
    courses of a study plan in a term """
    return OfferController.add_offer(plan_id)

@route('/admin/offers/<int:offer_id>', methods=['POST'])
def edit_offer(offer_id):
    """ Administrator, or the head of its unit or of one that contains it, changes an offer """
    return OfferController.edit_offer(offer_id)

@route('/admin/offers/<int:offer_id>/copy', methods=['POST'])
def copy_offer(offer_id):
    """ Administrator, or the head of its unit or of one that contains it, copies an offer with its
    sections to another term """
    return OfferController.copy_offer(offer_id)

@route('/admin/offers/<int:offer_id>/import', methods=['POST'])
def import_sections(offer_id):
    """ Administrator, or the head of its unit or of one that contains it, sent a file with the
    sections of an offer, or confirmed it """
    return SectionImportController.import_sections(offer_id)

@route('/admin/offers/<int:offer_id>/publish', methods=['POST'])
def publish_offer(offer_id):
    """ Administrator, or the head of its unit or of one that contains it, publishes an offer, or
    takes it back to its preparation """
    return OfferController.publish_offer(offer_id)

@route('/admin/offers/<int:offer_id>/delete', methods=['POST'])
def delete_offer(offer_id):
    """ Administrator, or the head of its unit or of one that contains it, deletes an offer with
    its sections """
    return OfferController.delete_offer(offer_id)

@route('/admin/offers/<int:offer_id>/professors')
def find_section_professors(offer_id):
    """ Administrator, or the head of its unit or of one that contains it, looks for the professors
    of a section of an offer, and for who coordinates a course """
    return find_professors_for(PlanOffer, offer_id)

@route('/admin/offers/<int:offer_id>/degrees')
def find_section_degrees(offer_id):
    """ Answer the degrees that a text finds, for the form of a section of an offer, which may be
    reserved for the ones that have its course """
    return find_reservable_degrees(offer_id)

@route('/admin/offers/<int:offer_id>/courses/<int:course_id>/coordinator', methods=['POST'])
def name_coordinator(offer_id, course_id):
    """ Administrator, or the head of the unit that teaches it or of one that contains it, names who
    coordinates a course of an offer """
    return CoordinatorController.name_coordinator(offer_id, course_id)

@route('/admin/offers/<int:offer_id>/courses/<int:course_id>/sections/new', methods=['POST'])
def add_offered_section(offer_id, course_id):
    """ Administrator, or the head of its unit or of one that contains it, adds a section of a
    course to an offer """
    return OfferedSectionController.add_section(offer_id, course_id)

@route('/admin/offers/<int:offer_id>/sections/<int:section_id>', methods=['POST'])
def edit_offered_section(offer_id, section_id):
    """ Administrator, or the head of its unit or of one that contains it, changes a section that an
    offer shows """
    return OfferedSectionController.edit_section(offer_id, section_id)

@route('/admin/offers/<int:offer_id>/sections/<int:section_id>/delete', methods=['POST'])
def delete_offered_section(offer_id, section_id):
    """ Administrator, or the head of its unit or of one that contains it, deletes a section that an
    offer shows """
    return OfferedSectionController.delete_section(offer_id, section_id)
