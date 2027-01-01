""" The grades of the students of a study plan in its courses (#256), for the table of the Students
tab of the page of a unit (static/js/admin/plan-progress.js), which is the one of the progress
of the students of a section (courses/section_progress.py) with the courses of the plan, in its
terms, instead of the exercises, and their credits instead of their weights. Each cell has the
last grade of the student in the course (students/course_attempt.py). Only who heads the unit
sees them (UnitAccess.sees_grades()): they are confidential. See "Grades of the students of the
degrees" in design/readme.adoc """
from flask_babel import gettext

from degrees.curriculum import Curriculum
from degrees.degree import StudyPlan
from degrees.plan_course import ELECTIVES, term_name
from students.course_attempt import CourseAttempt, attempts_by_course, attempts_of

def plan_progress(plan: StudyPlan, students: list) -> dict:
    """ Return the data of the table of the students (PlanStudent) of the plan: {contents: [...],
    students: [...], sections: [...]} (course_rows(), student_row() for each student, and
    section_view() for each section of their grades, by its position in the list) """
    terms = plan_terms(plan)
    courses = [item.course for items in terms.values() for item in items]
    user_ids = [place.student.user_id for place in students if place.student.user_id]
    attempts = attempts_by_course(attempts_of(user_ids, plan.degree.institution_id), courses)
    # The last grade of each student in each course. The course that they take again has none until
    # they attempt something, so it does not hide the previous one
    last = { key: graded[-1] for key, listed in attempts.items()
        if (graded := [attempt for attempt in listed if attempt.grade is not None]) }
    taken = { course_id for _, course_id in last }
    if ELECTIVES in terms:
        terms[ELECTIVES] = [item for item in terms[ELECTIVES] if item.course_id in taken]
    grades, sections = {}, {}
    for (user_id, course_id), attempt in last.items():
        position, _ = sections.setdefault(attempt.data, (len(sections), section_view(attempt)))
        grades.setdefault(user_id, {})[str(course_id)] = (attempt.grade, position)
    return { 'contents': course_rows(plan, terms),
        'students': [student_row(place, grades.get(place.student.user_id, {}))
            for place in students],
        'sections': [view for _, view in sections.values()] }

def plan_terms(plan: StudyPlan) -> dict:
    """ Return the courses of the plan (PlanCourse) by the number of their term, in its order, with
    the electives at the end (ELECTIVES). A course that the emphases have in several terms is only
    in the first one, and the slots (e.g. OPT-), which are not courses, in none """
    terms, seen = {}, set()
    for item in Curriculum(plan).plan_items:
        if item.course is not None and item.course_id not in seen:
            seen.add(item.course_id)
            terms.setdefault(item.term or ELECTIVES, []).append(item)
    return terms

def course_rows(plan: StudyPlan, terms: dict) -> list:
    """ Return the terms with their courses for the table, as graded_contents() of
    courses/section_progress.py: the type (term or course), level, number, and title of each one,
    and the name, the key of its grades, and the weight, its credits, of the courses """
    rows = []
    for number, items in terms.items():
        if items:
            rows.append({ 'type': 'term', 'level': 1, 'number': term_name(number, plan),
                'title': '' })
            rows += [{ 'type': 'course', 'level': 2, 'number': item.code, 'title': item.name,
                'name': str(item.course_id), 'weight': item.credits } for item in items]
    return rows

def student_row(place, grades: dict) -> dict:
    """ Return a student of the plan (PlanStudent) for the table: the id of their place in the plan,
    which its form changes, their data, whether they have an account, and their grades and the
    positions of the sections of them, by the ids of the courses, from the given ones, {course id:
    (grade, position)} """
    student = place.student
    return { 'id': place.id, 'username': student.student_code, 'fullname': student.fullname,
        'email': student.email, 'account': student.user_id is not None,
        'grades': { course_id: grade for course_id, (grade, _) in grades.items() },
        'attempts': { course_id: position for course_id, (_, position) in grades.items() } }

def section_view(attempt: CourseAttempt) -> dict:
    """ Return what the page tells about the section of an attempt: its code, and whether it goes
    on, so its grades still change """
    title = (gettext('Section %(code)s, in progress', code=attempt.code()) if attempt.is_current()
        else gettext('Section %(code)s', code=attempt.code()))
    return { 'title': title, 'current': attempt.is_current() }
