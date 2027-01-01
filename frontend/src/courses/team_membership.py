""" The sections that leave the teaching team of their course, or return to it (#255), which their
academic unit decides in its offer (the in_team of courses/offered_section.py). Who coordinates the
course neither changes nor sees a section out of the team, whose professors configure and assess it
alone. It leaves with the settings that it had, and its own copy of the assessment, with the grades
of its students. When it returns, it takes the settings and the assessment of the others, if none of
its grades is lost, but its own breakdowns of the components that are out of the team
(courses/section_breakdown.py). See "Sections out of the team" in design/readme.adoc """
from flask_babel import gettext, ngettext

from activity_log import log_event
from courses.assessment_form import tree_values
from courses.assessment_scheme import (MAX_DEPTH, SCHEME, TASKS, AssessmentComponent,
    AssessmentScheme)
from courses.course_controller import CourseController
from courses.course_grade import store_grades
from courses.course_section import CourseSection, section_code
from courses.repo_course import reported_names
from courses.rubric import assessed_sections, concepts_rubric, remove_unused_items
from courses.scheme_copy import SchemeCopy, move_grades
from courses.scheme_owner import applied_scheme
from courses.scheme_tree import remove_unused
from courses.section_breakdown import SectionBreakdown, open_components, section_scheme
from courses.section_repository import (configured_section, release_version, repo_changes,
    repo_error, take_settings, taken_version)
from courses.section_settings import SectionState, log_changes
from courses.section_team import SHARED_FIELDS, SectionTeam
from courses.task_dates import TaskDates
from courses.task_grade import TaskGrade
from db import db
from syllabi.section_syllabus import take_syllabus, team_syllabus

class TeamChange:
    """ What happens to a section when its unit says whether it is in the team: this class is for
    the ones where nothing else changes, a new section, or one that stays as it was """

    def __init__(self, section: CourseSection):
        """ Take the section, as it is before the change. The sections of its course must be locked
        (lock_teams()) """
        self.section = section

    @staticmethod
    def of(section: CourseSection, in_team: bool) -> 'TeamChange':
        """ Return the change of the section, stored or not, once it is in the team or out """
        if section.id is None or in_team == section.in_team:
            return TeamChange(section)
        return TeamReturn(section) if in_team else TeamExit(section)

    def error(self) -> str | None:
        """ Return why the section cannot do it, or None """
        return None

    def question(self) -> str | None:
        """ Return the question that the user accepts first, or None """
        return None

    def store(self):
        """ Change the section, in the session, before the rest of its data """

    def stored(self):
        """ Do what follows the commit of the change: the grades of the students, and the log """

class AssessmentChange(TeamChange):
    """ A change that gives the section another assessment """

    def __init__(self, section: CourseSection):
        super().__init__(section)
        # The tree of its scheme, for the log, and the other components that have the grades of its
        # tasks after the change, {id: id}, and the ones that have only their dates
        self.before, self.moved, self.dated = tree_values(section), {}, {}

    def use_scheme(self, scheme: AssessmentScheme, section_ids: list):
        """ Make the section use the scheme, whose components take its grades (moved) and the dates
        of its tasks, and delete what the sections of the given ids do not use anymore """
        self.section.assessment_scheme = scheme
        move_grades(self.section, self.moved)
        TaskDates.move(self.section.id, { **self.dated, **self.moved })
        db.session.flush()
        remove_unused(section_ids)
        remove_unused_items(section_ids)

    def stored(self):
        """ Calculate the grades of the students, and log the assessment of the section before and
        after the change, with the components that took its grades, since the events of these ones
        have the previous ones (rebuild() of courses/grade_history.py) """
        store_grades(self.section.id)
        after = tree_values(self.section)
        if after != self.before:
            log_event('assessment_apply', { 'section_id': self.section.id, 'before': self.before,
                'after': after, 'moved_components': list(map(list, self.moved.items())) },
                course=self.section.course_name, section_code=section_code(self.section))

class TeamExit(AssessmentChange):
    """ A section that leaves the team. It copies what it shares in its assessment: what is of the
    team, and what the other sections made before the coordinator applied an assessment to all """

    def store(self):
        """ Give the section its own assessment, with the grades of its tasks """
        others = { section.id for section in SectionTeam(self.section).sections
            if section != self.section }
        copy = SchemeCopy(self.section, lambda item: item.owner_team_id is not None
            or item.owner_section_id in others)
        # Its own breakdowns, which are of the section already, go to the components of the copy
        scheme = self.section.assessment_scheme
        scheme = copy.copy_scheme(section_scheme(self.section)) if copy.is_shared(scheme) \
            else scheme
        self.section.assessment_scheme = scheme
        db.session.flush()
        self.moved = copy.task_ids()
        self.use_scheme(scheme, [self.section.id, *others])

class TeamReturn(AssessmentChange):
    """ A section that returns to the team. Its grades go to the components of the assessment of the
    team with the same names that grade their tasks in the same way, as the ones that it copied """

    def __init__(self, section: CourseSection):
        super().__init__(section)
        self.team = SectionTeam(section, returns=True)
        self.state = SectionState.of(section)
        # The section whose settings it takes, and the assessment of the team, None if nobody
        # configured the others, or if they have several assessments yet
        self.model = configured_section(self.team.sections)
        self.scheme = applied_scheme(self.team.sections)
        # The schemes of the section that stay as its own breakdowns, {component id: scheme}
        self.kept = self.kept_breakdowns() if self.scheme else {}
        # The names of the components whose grades it would lose
        self.lost = self.match() if self.scheme else []

    def kept_breakdowns(self) -> dict:
        """ Return the schemes of the section that break down a component with the name of one that
        is out of the team, which the section goes on breaking down in its own way """
        own = { component.name.casefold(): component.breakdown
            for component in self.section.assessment_scheme.components
            if component.kind == SCHEME
            and component.breakdown.owner_section_id == self.section.id }
        return { component.id: own[component.name.casefold()]
            for component in open_components(self.scheme) if component.name.casefold() in own }

    def match(self) -> list:
        """ Find the components of the assessment of the team that take the grades of the section
        (moved), and return the names of the ones of the section that have none, but the ones of the
        breakdowns that it keeps """
        kept = { component.id for scheme in self.kept.values()
            for component in scheme.task_components() }
        own = { names: component for names, component
            in task_components(self.section.assessment_scheme.components)
            if component.id not in kept }
        others = dict(task_components(self.scheme.components))
        self.moved, lost = match_components(self.section, own, others)
        self.dated = same_names(own, others)
        return lost

    def error(self) -> str | None:
        """ Return the grades that the section would lose, in its tasks, its concepts, or its
        exercises, or None """
        if self.lost:
            return lost_error(self.lost)
        if (self.scheme and assessed_sections([self.section])
                and concepts_rubric(self.scheme).grading()
                != concepts_rubric(self.section.assessment_scheme).grading()):
            return gettext('The section has assessed concepts already with another rubric than the'
                ' one of the team.')
        return self.repo_error()

    def repo_error(self) -> str | None:
        """ Return why the section cannot show the version of the course that the team shows, or
        None """
        if self.model is None:
            return None
        course, commit = taken_version(self.section, self.team, self.model)
        if (course, commit) == (self.section.course, self.section.commit):
            return None
        changes = repo_changes(self.section, CourseController.load_course(course, self.model))
        if changes and changes.lost:
            return gettext('The repository of the team does not have these contents, whose grades'
                ' the section would lose: %(names)s.', names=reported_names(changes.lost))
        if changes and changes.pages is None:
            return gettext('The version of the course that the team shows could not be compared'
                ' with the one of the section. Try again later.')
        return repo_error([self.section] if course != self.section.course else [], course)

    def question(self) -> str | None:
        """ Return the question about what the section takes from the team, or None if it takes
        nothing """
        takes_settings = self.model is not None and (taken_version(self.section, self.team,
            self.model) != (self.section.course, self.section.commit) or any(
            getattr(self.model, name) != getattr(self.section, name) for name in SHARED_FIELDS))
        if (not takes_settings and not self.loses_letter()
                and self.scheme in (None, self.section.assessment_scheme)):
            return None
        return gettext('Section %(number)s of %(course)s returns to the team: its settings,'
            ' repository, assessment, and letter to the students will be the ones of the other'
            ' sections, and the grades of its students will be calculated with them. Continue?',
            number=self.section.padded_number(), course=self.section.offered_course.code)

    def loses_letter(self) -> bool:
        """ Return whether the letter that the professors of the section wrote is not the one of the
        team, which takes its place """
        own, other = self.section.syllabus, team_syllabus(self.others())
        return own is not None and other is not None and own.texts() != other.texts()

    def others(self) -> list:
        """ Return the sections of the team """
        return [section for section in self.team.sections if section != self.section]

    def store(self):
        """ Give the section the settings, the letter, and the assessment of the team """
        if self.model is not None:
            take_settings(self.section, self.team, self.model)
        take_syllabus(self.section, self.others())
        if self.scheme is not None:
            self.section.breakdowns = [SectionBreakdown(component_id=component_id, scheme=scheme)
                for component_id, scheme in self.kept.items()]
            self.use_scheme(self.scheme, [self.section.id])

    def stored(self):
        """ Release the version of the course that the section showed, and log its settings """
        super().stored()
        if (self.state.course, self.state.commit) != (self.section.course, self.section.commit):
            release_version(self.state.course, self.state.commit)
        log_changes(self.section, self.state.changes(self.section), SectionTeam(self.section))

def lost_error(names: list) -> str:
    """ Return the error of the components of a section with the given names, whose grades the
    assessment of the team does not take (match_components()) """
    return ngettext('The component %(names)s has grades, and the assessment of the team has none'
        ' with that name that grades its tasks in the same way.', 'The components %(names)s have'
        ' grades, and the assessment of the team has none with those names that grade their tasks'
        ' in the same way.', len(names), names=reported_names(names))

def match_components(section: CourseSection, own: dict, others: dict) -> tuple:
    """ Find which of the other components of tasks take the grades of the ones of the section,
    both as {(name, ...): component} (task_components()): the ones with the same names that grade
    in the same way as many tasks. Return them as {id: id of the other one}, and the names of the
    components whose grades would be lost """
    moved, lost = {}, []
    tasks = TaskGrade.last_tasks([component.id for component in own.values()],
        section.course_name, section_code(section))
    for names, component in own.items():
        other = others.get(names)
        if component.id not in tasks or other is component:
            continue
        if (other is None or other in own.values() or other.task_count < tasks[component.id]
                or task_grading(other) != task_grading(component)):
            lost.append(component.name)
        else:
            moved[component.id] = other.id
    return moved, lost

def same_names(own: dict, others: dict) -> dict:
    """ Return the other components of tasks with the names of the ones of a section, both as
    match_components() takes them, whatever they grade: {id: id of the other one} """
    return { component.id: others[names].id for names, component in own.items()
        if names in others and others[names] is not component }

def task_components(components: list, names: tuple = ()):
    """ Yield the components of tasks among the given ones of a scheme and in their breakdowns, with
    the names of the ones that contain each one and its own, which tell it in the tree without
    regard to case, as ((name, ...), component) """
    for component in components:
        path = (*names, (component.name or '').casefold())
        if component.kind == TASKS:
            yield path, component
        elif component.kind == SCHEME and len(path) <= MAX_DEPTH:
            yield from task_components(component.breakdown.components, path)

def task_grading(component: AssessmentComponent) -> tuple:
    """ Return how the component grades its tasks: with a rubric, with a scale, or neither """
    return (component.rubric and component.rubric.grading(),
        component.scale and component.scale.grading())
