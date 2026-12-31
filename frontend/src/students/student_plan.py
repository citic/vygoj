""" How a user advances in the study plans where they are a student (#256), for their home page: the
curriculum of each plan (degrees/curriculum.py), whose courses have a box for each time that they
took them (students/course_attempt.py), or tell whether they may take them, and the schedule of the
week of the student in each term. The page shows only the ones of the logged user. See "Study plans
of a student" and "Schedule of a student" in design/readme.adoc """
import collections
import dataclasses

import flask
from flask_babel import lazy_gettext
from sqlalchemy.orm import joinedload

from courses.concept_assessment import grade_text
from courses.course_section import CourseSection
from degrees.curriculum import Curriculum
from degrees.degree import StudyPlan
from degrees.plan_course import PlanCourse, bare_code
from degrees.plan_emphasis import PlanEmphasis
from degrees.requisites import all_codes, parse_requisites
from offers.week_schedule import section_view
from students.course_attempt import (CURRENT, FAILED, PASSED, UNGRADED, CourseAttempt,
    attempts_by_course, attempts_of)
from students.plan_student import plans_of
from students.student_term import shown_term, student_terms

# States of a course that the student has not taken: they passed its requisites, or lack some of
# them. A slot, e.g. OPT-, is not a course, and has no state
READY, LOCKED = 'ready', 'locked'
# The states of a course for the student, with their icons and names, which the colors of the boxes
# show too (static/css/student-plan.css)
ATTEMPT_STATES = {
    PASSED: ('check_circle', lazy_gettext('Passed course')),
    CURRENT: ('play_arrow', lazy_gettext('Course in progress')),
    FAILED: ('cancel', lazy_gettext('Failed course')),
    UNGRADED: ('remove', lazy_gettext('Finished without a grade')),
    READY: ('how_to_reg', lazy_gettext('You have its requisites')),
    LOCKED: ('lock', lazy_gettext('You lack requisites')),
}

@dataclasses.dataclass
class CourseBox:
    """ A course of the plan for the student """
    # A key of ATTEMPT_STATES, the one of the last attempt if they took it, or empty for a slot
    state: str
    # Each time that they took it (attempt_view()), from the first one to the last
    attempts: list
    # The codes of the requisites that they lack
    lacking: list

class StudentPlan:
    """ A study plan for one of its students """

    def __init__(self, plan: StudyPlan, attempts: list, students: dict):
        """ Take the attempts of the student in the institution of the plan, and their sections in
        each course (StudentSections), by its name """
        self.plan, self.students = plan, students
        # The id of its tab
        self.id = f'plan_{plan.id}'
        curriculum = Curriculum(plan)
        self.attempts = { course_id: found for (_, course_id), found in attempts_by_course(attempts,
            [item.course for item in curriculum.plan_items if item.course]).items() }
        emphasis = self.shown_emphasis(curriculum.plan_items)
        if emphasis:
            curriculum = Curriculum(plan, emphasis)
        # What the courses that the student took tell about the requisites that name them, by their
        # codes: the states of their attempts, none for the other courses of the plan
        self.states = collections.defaultdict(set)
        for attempt in attempts:
            self.states[bare_code(attempt.data.course_name)].add(attempt.state())
        self.items = { bare_code(item.code): item for item in curriculum.plan_items if item.course }
        for code, item in self.items.items():
            self.states[code].update(attempt.state() for attempt in self.of_course(item))
        self.curriculum = curriculum.view(can_edit=False)
        self.boxes = { item.id: self.box(item) for item in curriculum.items }
        self.passed_credits = min(self.curriculum['credits'], sum(item.credits
            for item in curriculum.items if item.course and PASSED in self.states_of(item.code)))
        self.schedule = self.week_schedule(attempts, { attempt: item.code
            for item in curriculum.plan_items for attempt in self.of_course(item) })

    def of_course(self, item: PlanCourse) -> list:
        """ Return the attempts of the student in the course of the plan """
        return self.attempts.get(item.course_id, [])

    def states_of(self, code: str) -> set | None:
        """ Return the states of the attempts of the student in the course of the code, or None if
        nothing is known about it: neither the plan has it, nor they took it """
        return self.states.get(bare_code(code))

    def shown_emphasis(self, plan_items: list) -> PlanEmphasis | None:
        """ Return the emphasis that the page shows: the one of the URL (?emphasis=<id>, 0 for the
        common courses), or else the one with the most courses that the student took and are not
        common, since VygOJ does not know which one they chose, or None """
        chosen = flask.request.args.get('emphasis', type=int)
        emphases = { emphasis.id: emphasis for emphasis in self.plan.emphases }
        if chosen == 0 or chosen in emphases:
            return emphases.get(chosen)
        taken = collections.Counter(emphasis for item in plan_items if self.of_course(item)
            for emphasis in item.emphases)
        return max(taken, key=lambda emphasis: (taken[emphasis], -emphasis.id), default=None)

    def box(self, item: PlanCourse) -> CourseBox:
        """ Return the course of the plan for the student """
        attempts = [self.attempt_view(attempt) for attempt in self.of_course(item)]
        if attempts or item.course is None:
            return CourseBox(attempts[-1]['state'] if attempts else '', attempts, [])
        lacking = self.lacking_of(item)
        return CourseBox(LOCKED if lacking else READY, [], lacking)

    def lacking_of(self, item: PlanCourse) -> list:
        """ Return the codes of the requisites and corequisites of the course of the plan that the
        student lacks """
        return list(dict.fromkeys([*lacking_codes(item.requisites, self.has_passed),
            *lacking_codes(item.corequisites, self.may_take)]))

    def lacking(self, course_id: int) -> list | None:
        """ Return the codes that the student lacks to take the course of the institution of the
        given id (lacking_of()), or None if the plan does not have it """
        return next((self.lacking_of(item) for item in self.items.values()
            if item.course_id == course_id), None)

    def has_passed(self, code: str) -> bool:
        """ Return whether the student passed the course of the code, or nothing is known about it,
        e.g. a requisite that the plan does not have, which is not their fault """
        states = self.states_of(code)
        return states is None or PASSED in states

    def may_take(self, code: str) -> bool:
        """ Return whether the student has the corequisite of the code: they passed it, take it now,
        or may take it at once with the course, because they have its requisites """
        item = self.items.get(bare_code(code))
        return (self.has_passed(code) or CURRENT in self.states_of(code)
            or item is not None and not lacking_codes(item.requisites, self.has_passed))

    def attempt_view(self, attempt: CourseAttempt) -> dict:
        """ Return an attempt for the page: when it was, the code of its section, its state, the
        grade, rounded, and with two decimals, empty without one, and the section that the student
        may enter, if any, which is the one that the page of the course shows (is_shown) or the
        other one that they take at once """
        section = attempt.section
        student = section and self.students.get(section.course_name)
        may_enter = student is not None and section in student.at_once
        return { 'id': attempt.id,
            'when': attempt.short_code(), 'code': attempt.code(), 'state': attempt.state(),
            'grade': grade_text(attempt.grade), 'exact_grade': grade_text(attempt.grade, 2),
            'section': section if may_enter else None,
            'is_shown': may_enter and section == student.shown }

    def week_schedule(self, attempts: list, codes: dict) -> dict | None:
        """ Return what the schedule of the week of the student needs
        (static/js/courses/student-schedule.js), given all their attempts in the institution, also
        in courses that the plan does not have, and the codes of the ones of the plan: the attempts,
        and the terms with the ids of theirs, and which one shows at first. None without them """
        terms = student_terms(attempts)
        if not terms:
            return None
        return { 'attempts': [lessons_view(attempt, codes.get(attempt)) for attempt in attempts],
            'terms': [{ 'name': term.name, 'attempts': [attempt.id
                for attempt in term.all_attempts()] } for term in terms],
            'shown': terms.index(shown_term(terms)) }

def lessons_view(attempt: CourseAttempt, code: str | None) -> dict:
    """ Return an attempt for the schedule: its state, the code of its course, the given one of the
    plan or else the one of the section, and the number, lessons, and details of the section, as in
    the schedule of an offer. A deleted section has no lessons """
    section, state = attempt.section, attempt.state()
    if section is None:
        view = { 'number': attempt.code()[-3:], 'details': '', 'lessons': [] }
    else:
        view = section_view(section,
            [link for link in section.professor_links if link.user.has_public_name()])
        code = code or section.offered_course and section.offered_course.code
    return { **view, 'id': attempt.id, 'code': code or attempt.data.course_name, 'state': state,
        'state_name': str(ATTEMPT_STATES[state][1]) }

def lacking_codes(requisites: str, has_course) -> list:
    """ Return the codes of the requisites of the text that the student lacks, given a function that
    tells whether they have the one of a code. One of the alternatives of a requisite is enough """
    return [code for alternatives in parse_requisites(requisites)
        if not any(all(map(has_course, codes)) for codes in alternatives)
        for code in all_codes([alternatives]) if not has_course(code)]

def student_plans(user_id: int, students: list) -> list:
    """ Return the study plans where the user is a student (StudentPlan), with their courses, given
    their sections in each course (StudentSections) """
    plans, attempts = plans_of(user_id), {}
    # What the schedule shows of each section
    options = (*CourseSection.card_options(), joinedload(CourseSection.offered_course))
    for plan in plans:
        institution_id = plan.degree.institution_id
        if institution_id not in attempts:
            attempts[institution_id] = attempts_of([user_id], institution_id, options)
    sections = { student.shown.course_name: student for student in students }
    return [StudentPlan(plan, attempts[plan.degree.institution_id], sections) for plan in plans]
