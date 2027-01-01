""" The copy of the sections of an offer of courses (offers/plan_offer.py), and of the coordinators
of its courses, to the offer of another term, since the ones of a term are usually like the ones of
a year before. See "Copy of an offer" in
design/readme.adoc """
from flask_babel import gettext, ngettext

from courses.course_section import taken_numbers
from db import db
from offers.offered_course import new_section, offer_sections, taught_courses
from offers.plan_offer import PlanOffer
from offers.professor_search import active_professors
from offers.teaching_team import TeachingTeam, find_teams

class OfferCopy:
    """ The sections and coordinators of an offer that a new one of the same study plan takes """
    # The sections to copy
    sections: list
    # The codes of the courses that already have sections in the term of the new offer, in the one
    # of another plan, and take none
    kept_codes: list
    # The names of the ones whose number is taken in the term, which add() finds
    taken_names: list
    # The teams whose coordinators the new offer takes (TeachingTeam)
    teams: list

    def __init__(self, source: PlanOffer, offer: PlanOffer):
        """ Find the sections of the source, given the new offer with its term, not stored yet. They
        are the ones that the unit made, also in the offer of another plan that shares the course,
        of the courses that the unit still teaches in the plan """
        self.source, self.offer, self.taken_names = source, offer, []
        courses = taught_courses(offer.plan)
        ids = list(courses)
        busy_ids = { section.offered_course_id for section in offer_sections(offer, ids) }
        sections = [section for section in offer_sections(source, ids)
            if section.offered_course_id in courses and section.unit.id == offer.unit.id]
        # The new ones have the campus that the unit has now, so two sections with the same number
        # in different campuses, if the unit moved between them, would be the same one
        unique = { (section.offered_course_id, section.number): section
            for section in reversed(sections) if section.offered_course_id not in busy_ids }
        self.sections = list(reversed(unique.values()))
        copied_ids = { section.offered_course_id for section in sections }
        self.kept_codes = [offered.course.code for course_id, offered in courses.items()
            if course_id in busy_ids & copied_ids]
        # The coordinators that the courses have in the term of the new offer, in the one of another
        # plan, stay
        named_ids = { team.course_id for team in find_teams(ids, offer) }
        self.teams = [team for team in find_teams(ids, source)
            if team.course_id not in named_ids]

    def add(self):
        """ Add the copies to the new offer, stored but not committed, for their professors to
        configure. They have what the unit decided of each section, but the professors who no longer
        are, and neither do they coordinate the courses. A section whose number another one took in
        the term, also of another institution whose course has the same name, is not copied """
        professor_ids = active_professors({ user_id for section in self.sections
            for user_id in section.professor_ids } | { team.coordinator_id for team in self.teams
            if team.coordinator_id is not None })
        for team in self.teams:
            if team.coordinator_id in professor_ids:
                db.session.add(TeachingTeam(course_id=team.course_id, year=self.offer.year,
                    term=self.offer.term, kind=self.offer.kind,
                    coordinator_id=team.coordinator_id))
        copied = []
        for section in self.sections:
            copy = new_section(self.offer, section.offered_course_id)
            if taken_numbers(copy.course_name, copy, [section.number]):
                self.taken_names.append(f'{section.offered_course.code} {section.padded_number()}')
                continue
            copied.append(section)
            copy.number, copy.virtuality = section.number, section.virtuality
            copy.room, copy.lesson_times = section.room, section.lesson_times
            copy.in_team = section.in_team
            copy.professor_ids = [user_id for user_id in section.professor_ids
                if user_id in professor_ids]
            # Also for the degrees that no longer have the course, so the copy is not for everybody
            copy.reserved_degrees = list(section.reserved_degrees)
            copy.modality = copy.first_modality()
            db.session.add(copy)
        self.sections = copied

    def message(self) -> str:
        """ Return what was copied, for the page """
        count = len(self.sections)
        text = ngettext('%(num)d section copied from %(source)s to %(offer)s.',
            '%(num)d sections copied from %(source)s to %(offer)s.', count,
            source=self.source.term_name(), offer=self.offer.term_name())
        if self.kept_codes:
            text += ' ' + gettext('These courses already had sections in the term, so theirs were'
                ' not copied: %(courses)s.', courses=', '.join(self.kept_codes))
        if self.taken_names:
            text += ' ' + gettext('These sections were not copied, because others of courses with'
                ' the same name already have their numbers in the term: %(sections)s.',
                sections=', '.join(self.taken_names))
        return text
