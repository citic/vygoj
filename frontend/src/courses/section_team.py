""" The sections that a teaching team configures together (#176): the ones of a course of an
institution in a term, whatever unit or campus offers them, but the complementary and free ones
(#253), which have teams of their own. Once somebody coordinates the course
(offers/teaching_team.py), only they change the settings of its sections, their assessment
(courses/scheme_owner.py), and their version, from any of them, and all of them change at once; the
professors of each section only see it, and change its password, if it may have one. Without a
coordinator, a section is configured alone by its professors, and so are the ones that their unit
takes out of the team (#255, courses/team_membership.py). The coordinator may also see the
grades of the sections that others teach, if their unit gives them the permission (#255). See
"Settings of a team" in design/readme.adoc """
import collections
import functools

import flask
from sqlalchemy.orm import joinedload, selectinload

from courses.course_section import CourseSection, taught_ids
from courses.offered_section import SectionProfessor, in_term_of
from courses.repo_course import RepoCourse
from db import db, is_id
from offers.teaching_team import TeachingTeam, find_teams
from users import User, has_role

# The settings that all the sections of a team have, with their repo
SHARED_FIELDS = ('modality', 'self_enroll', 'manual_enroll', 'cost', 'currency')
# The period of a section, which may be another one in some sections of a team, e.g. the ones that
# start two weeks later for the students who could not enroll before
OWN_PERIOD_FIELDS = ('duration', 'weeks', 'start_date', 'end_date', 'archive_date')

class SectionTeam:
    """ A section with the other ones that its settings are shared with, and what the logged user
    may do with them """

    def __init__(self, section: CourseSection, returns: bool = False):
        """ Find the team of the section, or the one that it is out of, if it returns to it """
        self.section = section
        self.user_id = User.logged_id()
        # Who coordinates the course of the section in its term, or None if nobody does, or if the
        # section is out of the team
        teams = find_teams([section.offered_course_id], section) \
            if section.in_team or returns else []
        self.team = teams[0] if teams and teams[0].coordinator else None

    @staticmethod
    def find(section_id: int, to_change: bool = False) -> 'SectionTeam':
        """ Return the section of the given id with its team, if the logged user is a professor who
        teaches it or coordinates its course, or else stop the request with 404 if it does not
        exist, or 403. If the request changes it, the other ones that change any section of the
        team wait until it ends """
        if to_change and is_id(section_id):
            # Only the columns, so the section is read after the other requests
            row = db.session.execute(db.select(CourseSection.offered_course_id,
                CourseSection.year, CourseSection.term, CourseSection.kind)
                .filter_by(id=section_id)).one_or_none()
            if row is not None:
                lock_teams([row.offered_course_id], row)
        section = CourseSection.find(section_id)
        if not User.logged_id() or not section:
            flask.abort(404)
        team = SectionTeam(section)
        if not team.teaches and not team.coordinates:
            flask.abort(403)
        return team

    @property
    def coordinator(self) -> User | None:
        """ Who coordinates the course of the section in its term, or None """
        return self.team and self.team.coordinator

    @property
    def teaches(self) -> bool:
        """ Whether the logged user is a professor of the section, who sees its students """
        return has_role('professor') and self.section.is_taught_by(self.user_id)

    @property
    def coordinates(self) -> bool:
        """ Whether the logged user coordinates the course of the section, also if they do not teach
        it, and then they only see its settings """
        return (has_role('professor') and self.team is not None
            and self.team.coordinator_id == self.user_id)

    @property
    def may_configure(self) -> bool:
        """ Whether the logged user changes the settings and the assessment of the section, updates
        it, and archives it: who coordinates its course, or its professors if nobody does """
        return self.coordinates or (self.teaches and self.team is None)

    @property
    def sees_password(self) -> bool:
        """ Whether the logged user sees and chooses the enrollment password of the section: its
        professors, or who coordinates its course if it has none. Nobody does if the study plans
        tell who enrolls in it """
        return not self.section.enrolls_by_plan and (self.teaches
            or (self.coordinates and not self.section.professor_links))

    @functools.cached_property
    def grades_viewer(self) -> User | None:
        """ Who coordinates the course and sees the grades of the students of the section without
        teaching it, or None. They only see them until the section is archived. Its professors and
        its students know it (grades_notice of course_header.html) """
        if (self.team is None or not self.team.gives_grades() or self.section.is_archived()
                or self.section.is_taught_by(self.team.coordinator_id)):
            return None
        return self.team.coordinator

    @property
    def sees_grades(self) -> bool:
        """ Whether the logged user is who coordinates the course and sees the grades of the section
        without teaching it, only to read them: never its students nor their work """
        return self.coordinates and self.grades_viewer is not None

    @functools.cached_property
    def sections(self) -> list:
        """ The sections that share their settings, by their numbers: the ones of the course in the
        term but the ones out of the team, also of the offers in preparation, which have them when
        they are published, or only this one if nobody coordinates it """
        if self.team is None:
            return [self.section]
        return db.session.scalars(db.select(CourseSection)
            .options(joinedload(CourseSection.course).joinedload(RepoCourse.repo),
                selectinload(CourseSection.professor_links).joinedload(SectionProfessor.user))
            .where(team_condition([self.team.course_id], self.team), CourseSection.in_team)
            .order_by(CourseSection.number, CourseSection.campus_code)).all()

    @property
    def shown_sections(self) -> list:
        """ The sections without the ones of the offers in preparation, for the pages """
        return [section for section in self.sections if section.is_shown()]

    @property
    def self_taught(self) -> list:
        """ The sections that the pages show whose students learn by themselves: nobody adds them,
        assesses their concepts, nor grades their tasks """
        return [section for section in self.shown_sections if section.is_self_taught]

    def log_values(self) -> dict:
        """ Return the code of the team for the events of the activity log about a change that its
        coordinator made in all its sections, or nothing """
        return { 'team_code': self.team.code() } if self.coordinates else {}

    def in_same_period(self) -> list:
        """ Return the other sections whose period is the one of this section, which change with it
        if the coordinator wants. Nobody confirmed the ones of the sections to configure, so they
        only go together """
        return [section for section in self.shown_sections if section != self.section
            and own_period(section) == own_period(self.section)]

    def to_move(self, course: RepoCourse | None) -> list:
        """ Return the sections that would show the course of another repo, or none, once the
        settings of this one choose the given one. A repo that was not chosen now, but is the one
        that this section had, goes to the others only if its owner shares it (shares()): else each
        section keeps its own """
        others = [section for section in self.sections if section.course != course]
        if course == self.section.course and (course is None or not self.shares(course)):
            return []
        return others

    def shares(self, course: RepoCourse) -> bool:
        """ Return whether the owner of the repo of the course shares it with the team: they
        coordinate it, or did, so a section that they do not teach shows it. The professors of the
        other sections would see what is in the repo of a colleague who only uses it in theirs """
        owner_id = course.repo.user_id
        return self.team is not None and (owner_id == self.team.coordinator_id
            or any(section.course == course and not section.is_taught_by(owner_id)
                for section in self.sections))

def own_period(section: CourseSection) -> tuple:
    """ Return whether the section is configured, and its period, to compare it """
    return section.configured, *(getattr(section, name) for name in OWN_PERIOD_FIELDS)

def team_condition(course_ids, item):
    """ Return the SQL condition of the sections of the courses of the institution of the given ids
    in the term of the given section, team, or offer, also of the ones out of their team """
    return db.and_(CourseSection.offered_course_id.in_(course_ids),
        in_term_of(CourseSection, item))

def lock_teams(course_ids: list, item):
    """ Make the requests that configure the sections of the courses of the given ids in the term
    of the given section, team, or offer wait until this one ends. Call it before reading them, but
    after locking the units, if the request does, as CourseSection.lock() """
    db.session.execute(db.select(CourseSection.id).where(team_condition(course_ids, item))
        .order_by(CourseSection.id).with_for_update())

def coordinated_sections(user_id: int) -> list:
    """ Return the sections of the courses that the user of the given id coordinates or
    coordinated, in every term, but the ones of the offers in preparation """
    return db.session.scalars(db.select(CourseSection).options(*CourseSection.card_options())
        .join(TeachingTeam, team_of_section()).where(TeachingTeam.coordinator_id == user_id,
            CourseSection.shown_condition())
        .order_by(*CourseSection.order())).all()

def team_of_section():
    """ Return the SQL condition that joins each section with its team, if it is in it """
    return db.and_(TeachingTeam.course_id == CourseSection.offered_course_id,
        in_term_of(TeachingTeam, CourseSection), CourseSection.in_team)

def coordinator_ids(section_ids: list) -> dict:
    """ Return who coordinates the courses of the sections of the given ids, as {section id: user
    id}, without the sections that nobody coordinates, with a single query """
    return dict(db.session.execute(db.select(CourseSection.id, TeachingTeam.coordinator_id)
        .join(TeachingTeam, team_of_section()).where(CourseSection.id.in_(section_ids),
            TeachingTeam.coordinator_id.is_not(None))).all())

def configured_ids(user_id: int, section_ids: list) -> set:
    """ Return which sections of the given ids the user of the given id configures
    (SectionTeam.may_configure): the ones that they coordinate, and the ones that they teach and
    nobody coordinates """
    coordinators = coordinator_ids(section_ids)
    taught = set(db.session.scalars(taught_ids(user_id).where(CourseSection.id.in_(section_ids))))
    return { section_id for section_id in section_ids
        if coordinators.get(section_id, user_id if section_id in taught else None) == user_id }

def add_teams(entries: list, user_id: int):
    """ Add to the rows of the sections of the cards of a professor (section_entries() of
    course_controller.py), the ones that they teach and the ones that they coordinate, whether they
    configure each one (may_configure), and how many sections an update of it changes (updated),
    and to each card how many of its sections they have to configure (unconfigured), with a single
    query """
    rows = [row for entry in entries for row in entry['sections']]
    sections = { row['section'].id: row['section'] for row in rows }
    coordinators = coordinator_ids(list(sections))
    # The sections of each team that show each repo, which an update changes at once
    together = collections.Counter(update_key(section) for section in sections.values()
        if coordinators.get(section.id) == user_id)
    for entry in entries:
        for row in entry['sections']:
            coordinator_id = coordinators.get(row['section'].id)
            row['may_configure'] = coordinator_id in (None, user_id)
            row['updated'] = together[update_key(row['section'])] if coordinator_id else 1
        entry['unconfigured'] = sum(row['may_configure'] and not row['section'].configured
            for row in entry['sections'])

def update_key(section: CourseSection) -> tuple:
    """ Return what the sections that are updated at once have in common """
    return (section.offered_course_id, section.year, section.term, section.kind,
        section.course_id)
