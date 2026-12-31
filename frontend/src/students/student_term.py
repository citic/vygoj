""" The terms where a student took courses of an institution (#256), whose lessons the schedule of
their home page shows, and the one that it shows at first. See "Schedule of a student" in
design/readme.adoc """
from courses.course_section import CourseSection
from courses.section_period import period_name
from students.course_attempt import CourseAttempt, section_order

class StudentTerm:
    """ A term with the times that a student took a course in it (CourseAttempt) """

    def __init__(self, year: int, term: str):
        # e.g. 2026-II, or empty for the sections that have neither year nor term
        self.name = period_name(year, term)
        # The attempts in the sections of the term, at least one, from the first one that started
        self.attempts = []
        # The ones in sections without a term, e.g. annual or indefinite, that are at the same time
        self.longer_attempts = []

    def all_attempts(self) -> list:
        """ Return the attempts whose lessons the student has in the term """
        return self.attempts + self.longer_attempts

    def overlaps(self, attempt: CourseAttempt) -> bool:
        """ Return whether the section of the attempt shares a day with one of the term. Nobody
        knows when the deleted ones ended """
        return attempt.section is not None and any(own.section.overlaps(attempt.section)
            for own in self.attempts if own.section)

    def sections_to_end(self) -> list[CourseSection]:
        """ Return the sections of the term that did not end """
        return [attempt.section for attempt in self.attempts if attempt.is_current()]

    def is_current(self) -> bool:
        """ Return whether the student has lessons of the term now """
        return any(section.has_started() for section in self.sections_to_end())

    def is_next(self) -> bool:
        """ Return whether the term did not start yet for the student """
        return bool(self.sections_to_end()) and not self.is_current()

def student_terms(attempts: list) -> list:
    """ Return the terms of the attempts of a student (StudentTerm), from the first one that started
    to the last. The sections without a term are in all the ones that share days with them, or else
    in one of their year """
    terms, longer = {}, []
    def term_of(attempt: CourseAttempt) -> StudentTerm:
        key = (attempt.data.year, attempt.data.term)
        return terms.setdefault(key, StudentTerm(*key))
    for attempt in attempts:
        if attempt.data.term:
            term_of(attempt).attempts.append(attempt)
        else:
            longer.append(attempt)
    shared = [(attempt, [term for term in terms.values() if term.overlaps(attempt)])
        for attempt in longer]
    for attempt, found in shared:
        for term in found:
            term.longer_attempts.append(attempt)
        if not found:
            term_of(attempt).attempts.append(attempt)
    return sorted(terms.values(), key=lambda term: section_order(term.attempts[0].data))

def shown_term(terms: list) -> StudentTerm:
    """ Return the term that the schedule shows at first, of the given ones, at least one: the last
    one in progress, or, between two terms, the next one where the student is enrolled, or else the
    last one that they took """
    current = [term for term in terms if term.is_current()]
    following = [term for term in terms if term.is_next()]
    return (current[-1:] or following[:1] or terms[-1:])[0]
