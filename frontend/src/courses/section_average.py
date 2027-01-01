""" The grades of the students of a section, loaded at once, with a query for the exercises, another
one for the concepts, and another one for the tasks: their average, which its professor sees in the
header of the page of the section, where the students see their grade in the one of the course page
(templates/course_header.html), and the one of each student, for the page that confirms its deletion
(courses/section_work.py) """
import vyg
from courses.concept_assessment import ConceptAssessment
from courses.course_controller import CourseController
from courses.course_section import CourseSection, Enrollment, section_code
from courses.material_points import weights_of
from courses.rubric import concepts_rubric
from courses.section_breakdown import section_scheme
from courses.section_grade import average_summary, grade_summary
from courses.student_concepts import StudentConcepts
from courses.student_tasks import StudentTasks
from courses.task_grade import TaskGrade
from db import db
from users import Progress

def section_average(section: CourseSection, course: vyg.Course) -> dict:
    """ Return the average of the grades of the students of the section, in the version of the
    course that it shows, for its page (average_summary()) """
    scheme = section_scheme(section)
    user_ids = db.session.scalars(db.select(Enrollment.user_id)
        .where(Enrollment.section_id == section.id, Enrollment.is_active())).all()
    *students, (nothing, _) = student_components(section, course, user_ids)
    return average_summary(students, nothing, scheme.component_weights(),
        scheme.component_names())

def student_grades(section: CourseSection, course: vyg.Course, user_ids: list) -> dict:
    """ Return the grade in the section of each user, also of the ones who withdrew from it, in the
    version of the course that it shows, as {user id: grade_summary()} """
    scheme = section_scheme(section)
    weights, names = scheme.component_weights(), scheme.component_names()
    return { user_id: grade_summary(*components, weights, names) for user_id, components
        in zip(user_ids, student_components(section, course, user_ids)) }

def student_components(section: CourseSection, course: vyg.Course, user_ids: list) -> list:
    """ Return the grades of the components of each user, in their order, and whether they
    attempted something of each one (StudentConcepts.component_grades()), and at the end the ones
    of a student who attempted nothing """
    code, scheme = section_code(section), section_scheme(section)
    grades = Progress.of_users(course.name, code, user_ids)
    records = ConceptAssessment.of_users(course.name, code, user_ids)
    tasks = TaskGrade.of_users([component.id for component in scheme.task_components()],
        course.name, code, user_ids)
    rubric, weights = concepts_rubric(scheme), scheme.component_weights()
    material_weights = weights_of(CourseController.material_values(course))
    def components(user_id: int | None) -> tuple:
        """ Return the grades of the components of the student (component_grades()) """
        student_tasks = StudentTasks(scheme, user_id, course.name, code, tasks.get(user_id, {}))
        return StudentConcepts(course, user_id, code, rubric, records.get(user_id, {})) \
            .component_grades(grades.get(user_id, {}), material_weights, weights,
                student_tasks.component_grades())
    return [components(user_id) for user_id in (*user_ids, None)]
