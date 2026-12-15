""" The progress of the students of a section, which its professor sees in the Students tab of the
page of the section (section.html): the contents of the version of the course that the section
shows, numbered as the course page numbers them, with its units and the problems and pages that
weigh something, and the students enrolled in the section with their grades in them. The page
(static/js/section/progress-table.js) shows them in a table, and weighs the grades of the units and
of the course by the points of their materials, as course.js does """

from courses.course_controller import MATERIAL_TYPES, CourseController
from courses.course_section import CourseSection, Enrollment, section_code
from db import db
from users import Progress, User

def section_progress(section: CourseSection) -> dict | None:
    """ Return the progress of the students of the section, as the Students tab of its page gets
    it: {contents: [...], students: [...]} (graded_contents(), and section_students() with their
    id, which the links to their reviews take), or None if the version of the course of the
    section cannot be loaded """
    course = CourseController.load_course(section.course, section)
    if course is None:
        return None
    points = CourseController.material_points(course)
    students = section_students(section.id)
    grades = Progress.of_users(course.name, section_code(section), [user.id for user in students])
    return {
        'contents': graded_contents(course.contents, points),
        'students': [{ 'id': user.id, 'username': user.username, 'fullname': user.fullname,
            'grades': grades.get(user.id, {}) } for user in students],
    }

def graded_contents(contents: list, points: dict, prefix: str = '', level: int = 3) -> list:
    """ Return the units (sections of the contents) and the problems and pages of the contents
    whose points ({name: points}) are more than 0, in the order of the course page, with its
    numbers (e.g. 4.3.7) and levels (3 for the top one, as the course page), as dictionaries with
    number, title, type, and level, and the name and points of the materials. Units without such
    materials are left out, and so are disabled items (their type starts with '_'), which the
    course page does not list, but they keep the numbers of the others """
    rows = []
    enabled = [item for item in contents if not item.type.startswith('_')]
    for index, item in enumerate(enabled, 1):
        number = f'{prefix}{index}'
        row = { 'number': number, 'title': item.title or item.folder or item.name,
            'type': item.type, 'level': level }
        if item.type in MATERIAL_TYPES and points.get(item.name, 0) > 0:
            rows.append({ **row, 'name': item.name, 'points': points[item.name] })
        elif item.type == 'section':
            inner = graded_contents(item.contents, points, f'{number}.', level + 1)
            if inner:
                rows += [row, *inner]
    return rows

def section_students(section_id: int) -> list:
    """ Return the users enrolled in the section, sorted by their full name and username """
    return db.session.scalars(db.select(User).join(Enrollment, Enrollment.user_id == User.id)
        .where(Enrollment.section_id == section_id)
        .order_by(User.fullname, User.username)).all()
