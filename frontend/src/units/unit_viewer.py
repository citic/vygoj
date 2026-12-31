""" What who opens the page of an academic unit sees in it, also a visitor without session (#248).
The degrees of a unit, with their study plans, and its professors are public, and only who manages
the unit changes them (units/unit_access.py). The study plans and the offers of courses in
preparation are not published yet, so only who manages the unit and its professors see them. See
"Public page of a unit" in design/readme.adoc """
import functools

from db import db
from degrees.degree import StudyPlan
from offers.plan_offer import PlanOffer
from units.academic_unit import AcademicUnit
from units.unit_access import UnitAccess
from units.unit_professor import UnitProfessor
from users import User

class UnitViewer:
    """ The logged user, or the visitor, who opens the page of a unit """

    def __init__(self, unit: AcademicUnit):
        self.unit = unit
        self.access = UnitAccess(is_public=True)
        # Whether they change the degrees and professors of the unit, and see all their data
        self.can_edit = self.access.may_add(unit)
        # Whether they also change the unit itself, in the tab of its settings
        self.can_configure = self.access.configures(unit)

    @functools.cached_property
    def works_here(self) -> bool:
        """ Whether they are a professor of the unit, by the status that its head chose: the one
        that the pages compute from the sections would hide the plans between two terms """
        user_id = User.logged_id()
        professor = None if user_id is None else db.session.scalar(db.select(UnitProfessor)
            .filter_by(unit_id=self.unit.id, user_id=user_id))
        return professor is not None and not professor.is_former()

    def sees_plan(self, plan: StudyPlan) -> bool:
        """ Return whether they see a study plan of the unit: a plan without a start is in
        preparation (PLAN_STATES) """
        return plan.start_date() is not None or self.can_edit or self.works_here

    def sees_offer(self, offer: PlanOffer) -> bool:
        """ Return whether they see an offer of a study plan of the unit: one in preparation is as a
        plan in preparation """
        return self.sees_plan(offer.plan) and (offer.is_published() or self.can_edit
            or self.works_here)
