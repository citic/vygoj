""" The average of the grades of the students of a section, which its professor sees in the header
of the page of the section, where the students see their grade in the one of the course page
(templates/course_header.html). The grades of every student are loaded at once, with a query for
the exercises, another one for the concepts, and another one for the tasks """
import vyg
from courses.concept_assessment import ConceptAssessment
from courses.course_controller import CourseController
from courses.course_section import CourseSection, Enrollment, section_code
from courses.material_points import weights_of
from courses.rubric import concepts_rubric
from courses.section_grade import average_summary
from courses.student_concepts import StudentConcepts
from courses.student_tasks import StudentTasks
from courses.task_grade import TaskGrade
from db import db
from users import Progress

def section_average(section: CourseSection, course: vyg.Course) -> dict:
    """ Return the average of the grades of the students of the section, in the version of the
    course that it shows, for its page (average_summary()) """
    code, scheme = section_code(section), section.assessment_scheme
    user_ids = db.session.scalars(db.select(Enrollment.user_id)
        .where(Enrollment.section_id == section.id)).all()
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
    return average_summary([components(user_id) for user_id in user_ids], components(None)[0],
        weights, scheme.component_names())
