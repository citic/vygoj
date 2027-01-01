""" The components of the assessment of a teaching team that each section may break down in its own
way (#255), since who coordinates the course left them out of the team. Any professor of the section
may take the breakdown of one for the section, a copy that they change in the Assessment tab of its
page, and give it back to have again the one of the team, if no grade is lost. The component keeps
its weight in the grade. See "Components out of the team" in design/readme.adoc """
import flask
from flask_babel import gettext

from courses.assessment_scheme import (MAX_BREAKDOWNS, TASKS, AssessmentComponent,
    AssessmentScheme)
from courses.course_section import CourseSection
from courses.scheme_copy import SchemeCopy
from courses.section_breakdown import (SectionBreakdown, open_components, own_breakdowns,
    section_scheme)
from courses.section_team import SectionTeam
from courses.team_membership import (AssessmentChange, lost_error, match_components,
    same_names, task_components)
from db import db

class OwnBreakdown(AssessmentChange):
    """ A section that takes the breakdown of a component: its copy of the one of the team, with
    the grades of its tasks """

    def __init__(self, section: CourseSection, component: AssessmentComponent):
        """ Take the component of the team, which the section does not break down in its own way """
        super().__init__(section)
        self.component = component

    def error(self) -> str | None:
        """ Return why the section cannot have another nested scheme, or None """
        # A component of tasks gets a scheme around it, and the other ones have theirs already
        nested = len(list(section_scheme(self.section).walk())) - 1
        if nested + (self.component.kind == TASKS) > MAX_BREAKDOWNS:
            return gettext('The assessment of a section has at most %(count)d nested schemes.',
                count=MAX_BREAKDOWNS)
        return None

    def is_shared(self, item) -> bool:
        """ Return whether the section copies the scheme, rubric, or scale to change it, since it
        has another owner. The ones of VygOJ are for everyone """
        return item.owner_section_id != self.section.id and (isinstance(item, AssessmentScheme)
            or not item.is_builtin())

    def store(self):
        """ Give the section its own breakdown, in the session """
        copy = SchemeCopy(self.section, self.is_shared)
        self.section.breakdowns.append(SectionBreakdown(component_id=self.component.id,
            scheme=copy.copy_component(self.component)))
        db.session.flush()
        self.moved = copy.task_ids()
        self.use_scheme(self.section.assessment_scheme, [self.section.id])

    def message(self) -> str:
        """ Return what the page tells after the change """
        return gettext('Section %(number)s has its own breakdown of %(name)s now: change it'
            ' below.', number=self.section.padded_number(), name=self.component.name)

class TeamBreakdown(AssessmentChange):
    """ A section that goes back to the breakdown that the team has for a component. The grades of
    its own one go to the components with the same names that grade their tasks in the same way """

    def __init__(self, section: CourseSection, component: AssessmentComponent):
        """ Take the component of the team, which the section breaks down in its own way """
        super().__init__(section)
        self.component = component
        own = dict(task_components(own_breakdowns(section)[component.id].components))
        others = dict(task_components([component] if component.kind == TASKS
            else component.breakdown.components))
        self.moved, self.lost = match_components(section, own, others)
        self.dated = same_names(own, others)

    def error(self) -> str | None:
        """ Return the grades that the section would lose, or None """
        return lost_error(self.lost) if self.lost else None

    def store(self):
        """ Delete the own breakdown of the section, in the session """
        self.section.breakdowns = [row for row in self.section.breakdowns
            if row.component_id != self.component.id]
        self.use_scheme(self.section.assessment_scheme, [self.section.id])

    def message(self) -> str:
        """ Return what the page tells after the change """
        return gettext('Section %(number)s has the breakdown of the team for %(name)s again.',
            number=self.section.padded_number(), name=self.component.name)

def change_breakdown(section_id: int, component_id: int, is_own: bool):
    """ Give the section its own breakdown of the component of the given id, or the one of the team
    again, and go back to the Assessment tab of its page, which tells what happened. Only for the
    professors of the section, whoever coordinates its course. Nothing changes if somebody did it
    already, e.g. in another tab """
    team = SectionTeam.find(section_id, to_change=True)
    if not team.teaches:
        flask.abort(403)
    section = team.section
    component = next((component for component in open_components(section.assessment_scheme)
        if component.id == component_id), None)
    if component is None:
        flask.abort(404)
    if is_own != (component.id in own_breakdowns(section)):
        change = (OwnBreakdown if is_own else TeamBreakdown)(section, component)
        error = change.error()
        if error is None:
            message = change.message()
            change.store()
            db.session.commit()
            change.stored()
            flask.flash(message, 'success')
        else:
            db.session.rollback()
            flask.flash(error, 'error')
    return flask.redirect(flask.url_for('get_section', section_id=section_id,
        _anchor='assessment'))
