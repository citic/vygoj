""" Who makes and changes the assessment schemes, rubrics, and scales of levels of a section
(#229, #176): the section, whose professors change the ones that it made, or its team, once
somebody coordinates its course (courses/section_team.py). Then only the coordinator changes them,
from the page of any section of the team, and what they apply is the assessment of all of them: the
sections use the same rows, which the team owns, instead of copies. The schemes with a name of a
team may be used in its course in other terms. An item that also grades a section that the
professor does not configure is read only until they copy it, so nobody changes the grades of the
students of others. The coordinator may leave components out of the team (#255), whose own
breakdowns in a section (courses/section_breakdown.py) are of the section, and only its professors
change them. See "Assessment of a team" and "Components out of the team" in design/readme.adoc """
from flask_babel import gettext

from courses.assessment_scheme import AssessmentScheme
from courses.offered_section import team_period
from courses.rubric import Rubric, schemes_with_items, tree_items
from courses.scheme_tree import section_label, sections_breaking_down, sections_using
from courses.section_breakdown import own_breakdowns, section_scheme
from courses.section_team import SectionTeam, configured_ids

class SchemeOwner:
    """ The section of a page, or its team if it has a coordinator, as the owner of the schemes,
    rubrics, and scales (the items) that the logged professor makes and changes in it """

    def __init__(self, team: SectionTeam):
        self.team = team
        self.section = team.section
        self.user_id = team.user_id
        # The sections that use each item of the page, and the ones that use it in their own
        # breakdowns, read once
        self.used_in = {}

    @property
    def sections(self) -> list:
        """ The sections that have the assessment, the one of the page among them """
        return self.team.sections

    @property
    def changed_sections(self) -> list:
        """ The sections whose assessment the logged user changes in the page: all of them, or only
        the one of the page for its professors, who change its own breakdowns """
        return self.sections if self.team.may_configure else [self.section]

    @property
    def may_edit(self) -> bool:
        """ Whether the logged user changes something of the assessment in the page """
        return self.team.may_configure or bool(self.own_schemes())

    @property
    def shows_team(self) -> bool:
        """ Whether the page tells which components of the scheme of the sections are in the team,
        only while somebody coordinates the course """
        return self.team.team is not None

    def own_schemes(self) -> dict:
        """ Return the own breakdowns of the section of the page, which the logged user changes if
        they teach it, as {component id: AssessmentScheme}. Who only coordinates the course sees
        the ones of the team """
        return own_breakdowns(self.section) if self.team.teaches else {}

    def shown_scheme(self):
        """ Return the scheme of the section as the page shows it: to who coordinates the course,
        the one that the sections share, which they change, and to the others, the one that grades
        the students of the section, with its own breakdowns """
        return self.section.assessment_scheme if self.team.coordinates \
            else section_scheme(self.section)

    @property
    def has_repo(self) -> bool:
        """ Whether some of the sections has a course with exercises or concepts """
        return any(section.course is not None for section in self.sections)

    def fields(self) -> dict:
        """ Return the values that make a new item of the section. The ones of the scheme that the
        sections share become of the team when the coordinator applies it (apply()) """
        return { 'owner_section': self.section }

    def owns(self, item) -> bool:
        """ Return whether the item is of the section or of its team, or of a section of the team,
        since nobody else changes it once somebody coordinates the course, and the logged user
        changes what is theirs. The own breakdowns of a section are only of its professors """
        if item.owner_team_id is not None:
            return (self.team.may_configure and self.team.team is not None
                and item.owner_team_id == self.team.team.id)
        if self.own_users(item):
            return self.team.teaches and item.owner_section_id == self.section.id
        return self.team.may_configure and item.owner_section_id in { section.id
            for section in self.sections }

    def read_users(self, item) -> tuple:
        """ Return the sections that use the stored item, and the ones of them that use it in their
        own breakdowns """
        key = type(item), item.id
        if key not in self.used_in:
            scheme_ids = schemes_of(item)
            self.used_in[key] = (sections_using(scheme_ids), sections_breaking_down(scheme_ids))
        return self.used_in[key]

    def users(self, item) -> list:
        """ Return the sections that use the stored item """
        return self.read_users(item)[0]

    def own_users(self, item) -> list:
        """ Return the sections that use the stored item in their own breakdowns """
        return self.read_users(item)[1]

    def strangers(self, item) -> list:
        """ Return the sections that use the stored item and whose students would get other grades
        with a change of it, though the logged user does not configure them, or does not teach the
        ones that use it in their own breakdowns """
        breaking_down = self.own_users(item)
        others = [section for section in self.users(item)
            if section not in breaking_down and section not in self.changed_sections]
        configured = configured_ids(self.user_id, [section.id for section in others]) \
            if others else set()
        return [section for section in others if section.id not in configured] + [section
            for section in breaking_down if not section.is_taught_by(self.user_id)]

    def may_change(self, item) -> bool:
        """ Return whether the logged user changes the stored item in the page, or else copies
        it """
        return self.owns(item) and not self.strangers(item)

    def notes(self, item) -> dict:
        """ Return what the page tells about an item, None for a new one: its owner, if it is
        somebody else, or empty if it was deleted (owner), the sections that make it read only
        (strangers), or else the other ones that a change affects (users). What the user only sees,
        since the coordinator decides it, needs none of them """
        notes = { 'owner': None, 'strangers': [], 'users': [] }
        if item is None or item.id is None or not (self.team.may_configure
                or self.section in self.own_users(item)):
            return notes
        if not self.owns(item):
            return { **notes, 'owner': owner_label(item) }
        strangers = self.strangers(item)
        if strangers:
            return { **notes, 'strangers': [section_label(section) for section in strangers] }
        return { **notes, 'users': [section_label(section) for section in self.users(item)
            if section not in self.changed_sections] }

    def to_move(self) -> list:
        """ Return the sections of the team with another scheme than the one of the page, which
        take it when the coordinator applies it """
        return [section for section in self.changed_sections
            if section.assessment_scheme_id != self.section.assessment_scheme_id]

    def apply(self, scheme: AssessmentScheme):
        """ Make all the sections use the stored scheme, in the session, and give the items of its
        tree that were of a section to the team, but not the own breakdowns of the sections, which
        are in no component of that tree. The columns change instead of the relationships, whose two
        updates would leave an item with two owners for a moment """
        if not self.team.may_configure:
            return
        for section in self.sections:
            section.assessment_scheme = scheme
        if self.team.team is None:
            return
        section_ids = { section.id for section in self.sections }
        rubrics, scales = tree_items(scheme)
        for item in (*(nested for nested, _ in scheme.walk()), *rubrics, *scales):
            if item.owner_section_id in section_ids:
                item.owner_section_id, item.owner_team_id = None, self.team.team.id

def schemes_of(item) -> set:
    """ Return the ids of the schemes that use a scheme, a rubric, or a scale """
    if isinstance(item, AssessmentScheme):
        return { item.id }
    return schemes_with_items({ item.id }) if isinstance(item, Rubric) \
        else schemes_with_items((), { item.id })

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
