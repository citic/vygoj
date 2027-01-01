""" The public page of an academic unit (#248), with the degrees that it offers
(degrees/degree_controller.py changes them) and the curriculum of their study plans, the courses
that it offers each term (offers/offer_controller.py), its professors
(units/professor_controller.py), and, for who manages the unit, the students of its degrees
(students/student_controller.py) and its form. UnitViewer tells what each user or visitor sees. See
"Public page of a unit" in design/readme.adoc """
import flask

from activity_log import log_event
from courses.section_calendar import today
from degrees.curriculum import Curriculum
from degrees.degree import StudyPlan
from degrees.degree_controller import degree_tab
from offers.offer_controller import chosen_offer, offer_tab
from outlines.curriculum_load_controller import curriculum_repos
from outlines.outline_controller import PublishForm, outline_rows
from students.student_controller import student_tab
from units.academic_unit import prefix_units
from units.professor_controller import professor_tab
from units.unit_access import UnitAccess
from units.unit_controller import UnitController
from units.unit_form import UnitForm
from units.unit_viewer import UnitViewer

class UnitPageController:
    """ Shows the page of a unit, and stores the form that it has """

    @staticmethod
    def get_unit(unit_id: int):
        """ Show the public page of the unit of the given id """
        return UnitPageController.show_unit(UnitViewer(UnitController.find_unit(unit_id)))

    @staticmethod
    def edit_unit(unit_id: int):
        """ Store the changes of the unit of the given id, from the form of its page, or show the
        page again with the errors of the form """
        access = UnitAccess.for_change()
        unit = UnitController.find_unit(unit_id)
        access.require(access.configures(unit))
        form = UnitController.make_form(unit, access)
        if form.validate_on_submit():
            head, logo = UnitController.check_form(form, unit, access)
            if not form.errors:
                old_values = unit.values()
                if UnitController.store(form, unit, head, logo):
                    changes = { name: [old, unit.values()[name]]
                        for name, old in old_values.items() if unit.values()[name] != old }
                    if changes:
                        log_event('academic_unit', { 'action': 'update', 'unit_id': unit.id,
                            'changes': changes })
                    return UnitController.saved(unit)
        return UnitPageController.show_unit(UnitViewer(unit), form)

    @staticmethod
    def show_unit(viewer: UnitViewer, refused_form: UnitForm | None = None):
        """ Show the page of the unit with its degrees, offers, and professors, and, for who changes
        it, with its form: the given one, whose errors the page shows, or else one with the current
        data """
        unit = viewer.unit
        form_view = {}
        if viewer.can_edit:
            # They come from the tree of the institution
            breadcrumbs = [UnitController.institutions_link(),
                UnitController.institution_link(unit.institution())]
        else:
            breadcrumbs = [{ 'href': flask.url_for('get_unit', unit_id=place.id),
                'text': place.short_name() } for place in unit.path()[:-1]]
        if viewer.can_configure:
            form = refused_form or UnitController.make_form(unit, viewer.access)
            form_view = UnitController.form_view(form, unit, viewer.access,
                breadcrumbs[-1]['href'])
        return UnitController.render(unit.full_name(), unit, breadcrumbs,
            can_edit=viewer.can_edit, degrees=degree_tab(viewer), professors=professor_tab(viewer),
            curriculum=UnitPageController.chosen_curriculum(viewer), offers=offer_tab(viewer),
            chosen_offer=chosen_offer(viewer), students=student_tab(viewer),
            shows_settings=refused_form is not None, **form_view)

    @staticmethod
    def chosen_curriculum(viewer: UnitViewer) -> dict | None:
        """ Return the curriculum of the study plan of the unit that the URL chooses (?plan=<id>),
        in one of its emphases or in the common courses (Curriculum.chosen()), or None without one.
        Who changes it also gets their repos that may load it, the outlines of the courses, and the
        units that teach the courses with each prefix. Stop the request with 404 if the unit has no
        such plan, or if the viewer does not see it """
        if 'plan' not in flask.request.args:
            return None
        plan = StudyPlan.find(flask.request.args.get('plan', type=int))
        if plan is None or plan.degree.unit_id != viewer.unit.id or not viewer.sees_plan(plan):
            flask.abort(404)
        view = Curriculum.chosen(plan).view(viewer.can_edit)
        if viewer.can_edit:
            view['repos'] = curriculum_repos()
            view['outline_rows'] = outline_rows(plan, viewer.access)
            view['publish_form'] = PublishForm(formdata=None, start_year=today().year)
            view['prefixes'] = { prefix: { 'id': unit.id, 'name': unit.full_name() }
                for prefix, unit in prefix_units(viewer.unit.institution()).items() }
        return view
