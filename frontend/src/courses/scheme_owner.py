""" Who makes and changes the assessment schemes, rubrics, and scales of levels of a section
(#229, #176): the section, whose professors change the ones that it made, or its team, once
somebody coordinates its course (courses/section_team.py). Then only the coordinator changes them,
from the page of any section of the team, and what they apply is the assessment of all of them: the
sections use the same rows, which the team owns, instead of copies. The schemes with a name of a
team may be used in its course in other terms. An item that also grades a section that the
professor does not configure is read only until they copy it, so nobody changes the grades of the
students of others. See "Assessment of a team" in design/readme.adoc """
from flask_babel import gettext

from courses.assessment_scheme import AssessmentScheme
from courses.offered_section import team_period
from courses.rubric import Rubric, sections_using_items, tree_items
from courses.scheme_tree import section_label, sections_using
from courses.section_team import SectionTeam, configured_ids

class SchemeOwner:
    """ The section of a page, or its team if it has a coordinator, as the owner of the schemes,
    rubrics, and scales (the items) that the logged professor makes and changes in it """

    def __init__(self, team: SectionTeam):
        self.team = team
        self.section = team.section
        self.user_id = team.user_id
        # The sections that use each item of the page, read once
        self.used_in = {}

    @property
    def sections(self) -> list:
        """ The sections that have the assessment, the one of the page among them """
        return self.team.sections

    @property
    def has_repo(self) -> bool:
        """ Whether some of the sections has a course with exercises or concepts """
        return any(section.course is not None for section in self.sections)

    def fields(self) -> dict:
        """ Return the values that make a new item theirs """
        return { 'owner_section': self.section } if self.team.team is None \
            else { 'owner_team': self.team.team }

    def owns(self, item) -> bool:
        """ Return whether the item is of the section or of its team, or of a section of the team,
        since nobody else changes it once somebody coordinates the course """
        if item.owner_team_id is not None:
            return self.team.team is not None and item.owner_team_id == self.team.team.id
        return item.owner_section_id in { section.id for section in self.sections } - { None }

    def users(self, item) -> list:
        """ Return the sections that use the stored item """
        key = type(item), item.id
        if key not in self.used_in:
            self.used_in[key] = sections_of(item)
        return self.used_in[key]

    def strangers(self, item) -> list:
        """ Return the sections that use the stored item and that the logged user does not
        configure, whose students would get other grades with a change of it """
        others = [section for section in self.users(item) if section not in self.sections]
        if not others:
            return []
        configured = configured_ids(self.user_id, [section.id for section in others])
        return [section for section in others if section.id not in configured]

    def may_change(self, item) -> bool:
        """ Return whether the logged user changes the stored item in the page, or else copies
        it """
        return self.team.may_configure and self.owns(item) and not self.strangers(item)

    def notes(self, item) -> dict:
        """ Return what the page tells about an item, None for a new one: its owner, if it is
        somebody else, or empty if it was deleted (owner), the sections that make it read only
        (strangers), or else the other ones that a change affects (users). Who only sees the
        assessment needs none of them """
        notes = { 'owner': None, 'strangers': [], 'users': [] }
        if item is None or item.id is None or not self.team.may_configure:
            return notes
        if not self.owns(item):
            return { **notes, 'owner': owner_label(item) }
        strangers = self.strangers(item)
        if strangers:
            return { **notes, 'strangers': [section_label(section) for section in strangers] }
        return { **notes, 'users': [section_label(section) for section in self.users(item)
            if section not in self.sections] }

    def to_move(self) -> list:
        """ Return the sections of the team with another scheme than the one of the page, which
        take it when the coordinator applies it """
        return [section for section in self.sections
            if section.assessment_scheme_id != self.section.assessment_scheme_id]

    def apply(self, scheme: AssessmentScheme):
        """ Make all the sections use the stored scheme, in the session, and give the items of its
        tree that were of a section to the team. The columns change instead of the relationships,
        whose two updates would leave an item with two owners for a moment """
        for section in self.sections:
            section.assessment_scheme = scheme
        if self.team.team is None:
            return
        rubrics, scales = tree_items(scheme)
        for item in (*(nested for nested, _ in scheme.walk()), *rubrics, *scales):
            if self.owns(item):
                item.owner_section_id, item.owner_team_id = None, self.team.team.id

def sections_of(item) -> list:
    """ Return the sections that a scheme, a rubric, or a scale grades """
    if isinstance(item, AssessmentScheme):
        return sections_using({ item.id })
    return sections_using_items({ item.id }) if isinstance(item, Rubric) \
        else sections_using_items((), { item.id })

def owner_label(item) -> str:
    """ Return the name of the section or of the team that owns the item, for its note, or an empty
    text if it was deleted """
    if item.owner_team is not None:
        return gettext('the sections of %(name)s in %(period)s', name=item.owner_team.course.code,
            period=team_period(item.owner_team))
    return section_label(item.owner_section) if item.owner_section is not None else ''

def applied_scheme(sections: list) -> AssessmentScheme | None:
    """ Return the scheme that the coordinator applied to the given sections of a team, which a new
    one takes too, or None while they have the ones that they made """
    schemes = { section.assessment_scheme for section in sections }
    if len(schemes) != 1:
        return None
    scheme = schemes.pop()
    return None if scheme.owner_section in sections else scheme
