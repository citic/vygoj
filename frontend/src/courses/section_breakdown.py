""" The own breakdowns of a section in the assessment of its teaching team (#255). The sections of
a coordinated course share their assessment scheme (courses/scheme_owner.py), but who coordinates
it may leave some of its components out of the team: each one keeps its weight in the grade, and
the professors of each section may change what is inside it for their section alone, a nested
scheme that the section owns (courses/component_change.py). Until they do, the section has the
breakdown of the team. Read the scheme of a section with section_scheme(), which has its own
breakdowns, and never from its assessment_scheme, which has the ones of the team. See "Components
out of the team" in design/readme.adoc """
from db import db
from courses.assessment_scheme import ADDED_KINDS, SCHEME, AssessmentScheme, SchemeTree

class SectionBreakdown(db.Model):
    """ The nested scheme that breaks down a component of the scheme of the team in a section, which
    the professors of the section change, instead of the one of the team """
    __tablename__ = 'section_breakdowns'
    # Deleting the section or the component deletes the row, and then remove_unused() of
    # courses/scheme_tree.py the scheme
    section_id = db.Column(db.Integer, db.ForeignKey('course_sections.id', ondelete='CASCADE'),
        primary_key=True)
    component_id = db.Column(db.Integer, db.ForeignKey('assessment_components.id',
        ondelete='CASCADE'), primary_key=True, index=True)
    # Not deleted while the section uses it
    scheme_id = db.Column(db.Integer, db.ForeignKey('assessment_schemes.id'), nullable=False,
        index=True)
    scheme = db.relationship(AssessmentScheme)

class OwnComponent:
    """ A component of the scheme of a team as a section with its own breakdown sees it: a component
    of a scheme, whatever it is for the team, with its place, name, and weight. Its key in the
    grades is the one that it has for the team """
    kind = SCHEME
    in_team = False
    # What only a component of tasks has
    task_count = counted = rubric = scale = None

    def __init__(self, component, breakdown: AssessmentScheme):
        """ Take the component of the team (AssessmentComponent), and the scheme that breaks it
        down in the section """
        self.component = component
        self.breakdown = breakdown
        self.id, self.name = component.id, component.name
        self.weight, self.description = component.weight, component.description

    def key(self) -> str:
        """ Return the key of the component in the grades of the pages """
        return self.component.key()

    def number(self, has_catalog: bool = True) -> int:
        """ Return the number of the component in the tables of its scheme """
        return self.component.number(has_catalog)

    def task_total(self) -> int:
        """ Return the number of assessment tasks of the tree of its breakdown """
        return self.breakdown.task_total()

    def values(self) -> dict:
        """ Return the fields of the component in the section (COMPONENT_FIELDS) """
        return { **self.component.values(), 'kind': SCHEME, 'task_count': None, 'counted': None,
            'breakdown_id': self.breakdown.id, 'rubric_id': None, 'scale_id': None }

class SectionScheme(SchemeTree):
    """ The scheme of a team as a section with its own breakdowns sees it, read only """
    nested = False

    def __init__(self, scheme: AssessmentScheme, breakdowns: dict):
        """ Take the scheme, and the own breakdowns of the section, {component id: scheme} """
        self.id, self.name = scheme.id, scheme.name
        self.description, self.lock_minutes = scheme.description, scheme.lock_minutes
        self.components = [OwnComponent(component, breakdowns[component.id])
            if component.id in breakdowns else component for component in scheme.components]

def open_components(scheme: AssessmentScheme) -> list:
    """ Return the components of the scheme that each section may break down in its own way: the
    ones that who coordinates the course left out of the team. The ones of the catalog come from
    the repo, and the ones of a nested scheme are of the component that it breaks down """
    return [component for component in scheme.components
        if component.kind in ADDED_KINDS and not component.in_team]

def own_breakdowns(section) -> dict:
    """ Return the schemes that break down the components of the scheme of the section
    (CourseSection) only in it, as {component id: AssessmentScheme}. Most sections have none, and
    need no query """
    open_ids = { component.id for component in open_components(section.assessment_scheme) }
    return { row.component_id: row.scheme for row in section.breakdowns
        if row.component_id in open_ids } if open_ids else {}

def section_scheme(section) -> AssessmentScheme | SectionScheme:
    """ Return the scheme that grades the students of the section (CourseSection), with its own
    breakdowns, or else a scheme with the defaults, which is not stored, without a section: the
    professor and administrators see a course without it """
    if section is None:
        return AssessmentScheme()
    breakdowns = own_breakdowns(section)
    return SectionScheme(section.assessment_scheme, breakdowns) if breakdowns \
        else section.assessment_scheme
