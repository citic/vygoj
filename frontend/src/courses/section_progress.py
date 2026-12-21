""" The progress of the students of a section, which its professor sees in the Activities and
Concepts tabs of the page of the section (section.html), each one in a table
(static/js/section/progress-table.js). The Activities tab has the contents of the version of the
course that the section shows, numbered as the course page numbers them, with its units and the
problems and pages that weigh something, and the grades of the students enrolled in the section
in them; the page weighs the grades of the units and of the course by the points of their
materials, as course.js does. The Concepts tab has the topics and concepts of the concept map of
that version, in the order of its tree, and the achievement of the students in each concept
(courses/concept_assessment.py); the page weighs the grades of the topics and of the concepts by the
weights of the concepts, as concepts_grade() does """

from flask_babel import get_locale

from courses.concept_assessment import DEFAULT_SCALE, AssessmentScale, ConceptAssessment
from courses.concept_map import ConceptMap, Topic
from courses.course_controller import MATERIAL_TYPES, CourseController
from courses.course_section import CourseSection, Enrollment, section_code
from db import db
from users import Progress, User

def section_progress(section: CourseSection) -> dict | None:
    """ Return the progress of the students of the section, as the tabs of its page get it: the
    number of its students, and the data of the table of each tab, as {students: count,
    activities: {contents: [...], students: [...]}, concepts: {...}}, whose concepts are None in a
    course without concepts (activity_progress() and concept_progress()). Return None if the
    version of the course of the section cannot be loaded """
    course = CourseController.load_course(section.course, section)
    if course is None:
        return None
    students = section_students(section.id)
    code = section_code(section)
    return {
        'students': len(students),
        'activities': activity_progress(course, code, students),
        'concepts': concept_progress(course.name, course.concept_map or ConceptMap(), code,
            students, section.assessment_scheme.scale()),
    }

def student_rows(students: list, grades: dict) -> list:
    """ Return the students of a table of the page of a section, with their id, which the links to
    their pages take, and their grades in the items of the table ({user id: {key: grade}}) """
    return [{ 'id': user.id, 'username': user.username, 'fullname': user.fullname,
        'grades': grades.get(user.id, {}) } for user in students]

def activity_progress(course, code: str, students: list) -> dict:
    """ Return the progress of the students of the section of the given code in the activities of
    the course, for the Activities tab of its page: {contents: [...], students: [...]}
    (graded_contents(), and student_rows() with their grades by the names of the materials) """
    points = CourseController.material_points(course)
    grades = Progress.of_users(course.name, code, [user.id for user in students])
    return { 'contents': graded_contents(course.contents, points),
        'students': student_rows(students, grades) }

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

def concept_progress(course: str, concept_map: ConceptMap, code: str, students: list,
        scale: AssessmentScale = DEFAULT_SCALE) -> dict | None:
    """ Return the achievement of the students of the section of the given code in the concepts
    of the map of the course, for the Concepts tab of its page: {contents: [...], students: [...]}
    (concept_contents(), and student_rows() with the achievement of the concepts that have levels,
    by their code, with two decimals, with the scale of the assessment scheme of the section), or
    None if the map has no concepts """
    if not concept_map.concepts:
        return None
    records = ConceptAssessment.of_users(course, code, [user.id for user in students])
    grades = {}
    for user_id, concepts in records.items():
        achievements = { concept: record.achievement(scale)
            for concept, record in concepts.items() if concept in concept_map.concepts }
        grades[user_id] = { concept: round(achievement, 2)
            for concept, achievement in achievements.items() if achievement is not None }
    return { 'contents': concept_contents(concept_map, str(get_locale())),
        'students': student_rows(students, grades) }

def concept_contents(concept_map: ConceptMap, language: str) -> list:
    """ Return the topics and concepts of the map in the order of its tree: each topic, its
    concepts, and then the topics inside it, with their code, title (their name in the language),
    type (topic or concept), and level (1 for the topics of the map, and the one of the topics
    inside a topic for its concepts), and the weight of the concepts. Topics without concepts,
    also inside them, are left out """
    rows = []
    for topic in concept_map.walk():
        if not has_concepts(topic):
            continue
        rows.append({ 'code': topic.code, 'title': concept_map.text(topic.name, language),
            'type': 'topic', 'level': topic.level })
        for concept_code in topic.concepts:
            concept = concept_map.concepts[concept_code]
            rows.append({ 'code': concept_code, 'type': 'concept', 'level': topic.level + 1,
                'title': concept_map.text(concept.name, language), 'weight': concept.weight })
    return rows

def has_concepts(topic: Topic) -> bool:
    """ Return whether the topic or the topics inside it have concepts. The map bounds the levels
    of its topics (MAX_TOPIC_DEPTH), so the recursion is bounded too """
    return bool(topic.concepts) or any(has_concepts(inner) for inner in topic.topics)

def section_students(section_id: int) -> list:
    """ Return the users enrolled in the section, sorted by their full name and username """
    return db.session.scalars(db.select(User).join(Enrollment, Enrollment.user_id == User.id)
        .where(Enrollment.section_id == section_id)
        .order_by(User.fullname, User.username)).all()
