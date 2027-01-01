""" The progress of the students of a section, which its professor sees in the Exercises and
Concepts tabs of the page of the section (section.html), each one in a table
(static/js/section/progress-table.js). The Exercises tab has the contents of the version of the
course that the section shows, numbered as the course page numbers them, with its units and the
problems and pages that have points, and the grades of the students enrolled in the section in them;
the page weighs the grades of the units and of the course by the weights of their materials, as
contents-table.js does. The Concepts tab has the topics and concepts of the concept map of that
version, in the order of its tree, and the achievement of the students in each concept
(courses/concept_assessment.py); the page weighs the grades of the topics and of the concepts by the
weights of the concepts, as concepts_grade() does. It also has the problems and pages that cite each
concept, so the professor finds the concepts that no content of the course covers. The Others tab
has the components that the professor added to the assessment scheme of the section (#229), the
components of their nested schemes inside them, and the tasks of the components of tasks, and the
scores of the students in them (courses/task_grade.py); the page averages the best tasks that count
of each component of tasks, and weighs the components of each scheme by their weights. Who
coordinates the course gets the same tables with less data of the students, if they may see their
grades (coordinator_progress()) """

from flask_babel import get_locale, gettext

from avatars import avatar_url
from courses.assessment_scheme import MAX_DEPTH, TASKS
from courses.student_tasks import added_components
from courses.concept_assessment import ConceptAssessment
from courses.concept_map import ConceptMap, Topic
from courses.course_contents import MATERIAL_TYPES, list_materials
from courses.course_controller import CourseController
from courses.course_section import CourseSection, Enrollment, section_code, with_version
from courses.material_points import concepts_of, drafts_of
from courses.rubric import concepts_rubric
from courses.section_breakdown import section_scheme
from courses.student_dates import student_extensions
from courses.task_grade import TaskGrade
from db import db
from users import Progress, User

def section_progress(section: CourseSection) -> dict | None:
    """ Return the progress of the students of the section, as the tabs of its page get it: the
    number of its students, and the data of the table of each tab, as {students: count,
    exercises: {contents: [...], students: [...]}, concepts: {...}, others: {...}}, whose concepts
    are None in a course without concepts, and whose others are None without components of tasks
    (exercise_progress(), concept_progress(), and task_progress()). Return None if the version of
    the course of the section cannot be loaded """
    course = CourseController.section_course(section)
    if course is None:
        return None
    students = section_students(section.id)
    code = section_code(section)
    return {
        'students': len(students),
        'exercises': exercise_progress(course, section, students),
        'concepts': concept_progress(course, section, students),
        'others': task_progress(section_scheme(section), course, code, students),
    }

def coordinator_progress(section: CourseSection, sees_course: bool) -> dict | None:
    """ Return the progress of the students of the section (section_progress()) for who coordinates
    its course without teaching it, and may see their grades (SectionTeam.sees_grades): of each
    student only their name and grades. Their usernames may be their emails, and their ids would
    link to their pages, which only the professors of the section open. The materials that cover
    each concept are links only for who sees the contents of the course (sees_course) """
    progress = section_progress(section)
    if progress is None:
        return None
    for table in filter(None, (progress[kind] for kind in ('exercises', 'concepts', 'others'))):
        table['students'] = [{ 'username': row['fullname'] or gettext('Student %(number)s',
            number=number), 'fullname': '', 'grades': row['grades'] }
            for number, row in enumerate(table['students'], 1)]
    if progress['concepts'] and not sees_course:
        for material in progress['concepts']['materials'].values():
            del material['url']
    return progress

def has_progress(section: CourseSection) -> bool:
    """ Return whether a student enrolled in the section has a grade, also 0, in an exercise of its
    course """
    return db.session.scalar(db.select(Progress.id)
        .join(Enrollment, Enrollment.user_id == Progress.user_id)
        .where(Enrollment.section_id == section.id, Enrollment.is_active(),
            Progress.course == section.course_name,
            Progress.section_code == section_code(section)).limit(1)) is not None

def student_rows(students: list, grades: dict) -> list:
    """ Return the students of a table of the page of a section, with their id, which the links to
    their pages take, their grades in the items of the table ({user id: {key: grade}}), and the URL
    of their small avatar, only the ones who have one """
    return [{ 'id': user.id, 'username': user.username, 'fullname': user.fullname,
        'grades': grades.get(user.id, {}),
        **({ 'avatar': avatar_url(user.avatar_guid, 'small') } if user.avatar_guid else {}) }
        for user in students]

def exercise_progress(course, section: CourseSection, students: list) -> dict:
    """ Return the progress of the students of the section in the exercises of the course, for the
    Exercises tab of its page: {contents: [...], students: [...]} (graded_contents(), and
    student_rows() with their grades by the names of the materials, and, for the ones with
    extensions of the deadlines, their extensions by those names, student_extensions()) """
    values = CourseController.material_values(course)
    grades = Progress.of_users(course.name, section_code(section), [user.id for user in students])
    extensions = student_extensions(course, section)
    return { 'contents': graded_contents(course.contents, values),
        'students': [{ **row, 'extensions': extensions[row['id']] } if row['id'] in extensions
            else row for row in student_rows(students, grades)] }

def content_title(item) -> str:
    """ Return the title of a section, problem, or page of a course, as the course page shows it """
    return item.title or item.folder or item.name

def graded_contents(contents: list, values: dict, prefix: str = '', level: int = 3) -> list:
    """ Return the units (sections of the contents) and the problems and pages of the contents
    whose points in the values ({name: MaterialValue}) are more than 0, in the order of the course
    page, with its numbers (e.g. 4.3.7) and levels (3 for the top one, as the course page), as
    dictionaries with number, title, type, and level, and the name and weight of the materials,
    also the ones that weigh 0. Units without such
    materials are left out, and so are disabled items (their type starts with '_'), which the
    course page does not list, but they keep the numbers of the others """
    rows = []
    enabled = [item for item in contents if not item.type.startswith('_')]
    for index, item in enumerate(enabled, 1):
        number = f'{prefix}{index}'
        row = { 'number': number, 'title': content_title(item), 'type': item.type, 'level': level }
        if item.type in MATERIAL_TYPES:
            value = values.get(item.name)
            if value and value.points > 0:
                rows.append({ **row, 'name': item.name, 'weight': value.weight })
        elif item.type == 'section':
            inner = graded_contents(item.contents, values, f'{number}.', level + 1)
            if inner:
                rows += [row, *inner]
    return rows

def concept_progress(course, section: CourseSection, students: list) -> dict | None:
    """ Return the achievement of the students of the section in the concepts of the map of the
    course, for the Concepts tab of its page: {contents: [...], materials: {...}, students: [...]}
    (concept_contents() with the materials that cite each concept, their concept_materials(), and
    student_rows() with the achievement of the concepts that have values, by their code, with two
    decimals, with the rubric of the concepts of the section), or None if the map has no
    concepts """
    concept_map = course.concept_map or ConceptMap()
    if not concept_map.concepts:
        return None
    cited = concepts_of(CourseController.material_values(course))
    materials = concept_materials(course, section, cited)
    rubric = concepts_rubric(section.assessment_scheme)
    records = ConceptAssessment.of_users(course.name, section_code(section),
        [user.id for user in students])
    grades = {}
    for user_id, concepts in records.items():
        achievements = { concept: record.achievement(rubric)
            for concept, record in concepts.items() if concept in concept_map.concepts }
        grades[user_id] = { concept: round(achievement, 2)
            for concept, achievement in achievements.items() if achievement is not None }
    contents = concept_contents(concept_map, str(get_locale()))
    for row in contents:
        if row['type'] == 'concept':
            row['materials'] = [name for name in materials if row['code'] in cited[name]]
    return { 'contents': contents, 'materials': materials,
        'students': student_rows(students, grades) }

def concept_materials(course, section: CourseSection, cited: dict) -> dict:
    """ Return the problems and pages of the course that cite some concept of its map, in the order
    of the course page, from the concepts that each one cites ({name: codes}), as {name: {number,
    title, url, draft}}: its number and title in the course page, the URL where its professor sees
    it, whose links come back to the course page of the section, and whether it is a draft, which
    does not cover its concepts yet, since the students do not see it. Disabled ones are left out,
    as in the course page """
    drafts = drafts_of(CourseController.material_values(course))
    return { item.name: { 'number': number, 'title': content_title(item),
            'url': with_version(item.build_url(), section), 'draft': item.name in drafts }
        for number, item in list_materials(course.contents)
        if any(code in course.concept_map.concepts for code in cited.get(item.name, ())) }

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

def task_progress(scheme, course, code: str, students: list) -> dict | None:
    """ Return the scores of the students of the section of the given course and code in the tasks
    of the components of tasks of the tree of its scheme (AssessmentScheme), for the Others tab of
    its page: {contents: [...], students: [...]} (task_contents(), and student_rows() with the
    scores of the tasks that have one, by the id of their component and their number, e.g. 12.3),
    or None if the tree has no components with tasks """
    components = [component for component in scheme.task_components() if component.task_count]
    if not components:
        return None
    rows = TaskGrade.of_users([component.id for component in components], course.name, code,
        [user.id for user in students])
    grades = { user_id: { f'{component_id}.{number}': grade.score
        for component_id, tasks in by_component.items() for number, grade in tasks.items()
        if grade.score is not None } for user_id, by_component in rows.items() }
    return { 'contents': task_contents(added_components(scheme), has_catalog=bool(course.repo)),
        'students': student_rows(students, grades) }

def task_contents(components: list, prefix: str = '', level: int = 1,
        has_catalog: bool = True) -> list:
    """ Return the given components that have tasks, in the order of the scheme: each component,
    with its name (its key at the first level, e.g. tasks2, or else component and its id), its
    title (its name), its number (the one in the table of its scheme, AssessmentComponent.number(),
    after the number of the component that it breaks down, e.g. 4.2), type, level, and weight,
    and, for a component of tasks, the number of its tasks that count, and then its tasks, with
    their name (the id of the component and their number), title, number (e.g. 3.2), type, and
    level (one more than the one of their component), or, for a component of a scheme, the
    components of its breakdown, one level more """
    rows = []
    for component in components:
        if not component.task_total():
            continue
        number = f'{prefix}{component.number(has_catalog)}'
        rows.append({ 'name': component.key() if level == 1 else f'component{component.id}',
            'title': component.name, 'number': number, 'type': 'component', 'level': level,
            'weight': component.weight })
        if component.kind == TASKS:
            rows[-1]['counted'] = component.counted or component.task_count
            rows += [{ 'name': f'{component.id}.{task}', 'title': f'{component.name} {task}',
                'number': f'{number}.{task}', 'type': 'task', 'level': level + 1 }
                for task in range(1, component.task_count + 1)]
        elif level <= MAX_DEPTH:
            rows += task_contents(added_components(component.breakdown), f'{number}.', level + 1)
    return rows

def section_students(section_id: int) -> list:
    """ Return the users enrolled in the section, sorted by their full name and username """
    return db.session.scalars(db.select(User).join(Enrollment, Enrollment.user_id == User.id)
        .where(Enrollment.section_id == section_id, Enrollment.is_active())
        .order_by(User.fullname, User.username)).all()
