""" The home page: the study plans of the user, with how they advance in each one, and the lists of
their courses, the ones that they prepare, teach, and coordinate, the ones where they are enrolled,
and the open sections where they may enroll. It is apart from course_controller.py because it shows
the stored grades (courses/course_grade.py), which import it """
import flask

from courses.course_controller import CourseController
from courses.course_section import CourseSection, Enrollment, current_section, section_code
from courses.instructor import load_instructors
from courses.repo_course import RepoCourse
from courses.section_schedule import day_names
from courses.section_team import add_teams, coordinated_sections
from courses.student_sections import StudentSections
from students.admission import RESERVED, Admission
from students.student_plan import ATTEMPT_STATES, student_plans
from users import Progress, User, has_role

# Courses in each page of a list of the home page, and sections of a course beyond which its card
# splits them in pages of this size, with a search (static/js/courses/courses.js)
COURSES_PER_PAGE = 10
SECTIONS_PER_PAGE = 10
# The lists of courses, in the order of their tabs, which have the ones of the study plans between
# both groups
PROFESSOR_LISTS = ('prepared_courses', 'taught_courses', 'coordinated_courses')
STUDENT_LISTS = ('enrolled_courses', 'complementary_courses', 'free_courses', 'available_courses')

def prepared_entries(repo_courses: list) -> list:
    """ Return the cards of the courses of the repos of a professor that can be loaded, as
    dictionaries with the course, its row, the number of its students in every section, and,
    if several repos have the course, the one that the links of the card open (version) """
    counts = Enrollment.course_counts(CourseSection.course_id.in_(
        [repo_course.id for repo_course in repo_courses]))
    repeated = RepoCourse.repeated_names([repo_course.name for repo_course in repo_courses])
    entries = []
    for repo_course in repo_courses:
        course = CourseController.load_course(repo_course)
        if course:
            entries.append({ 'course': course, 'repo_course': repo_course,
                'students': counts.get((repo_course.id, repo_course.name), 0),
                'version': repo_course if repo_course.name in repeated else None })
    return entries

def section_entries(sections: list, professor_id: int = None) -> list:
    """ Return the cards of the courses of the sections that can be loaded, in the order of
    the sections, as dictionaries with the course, its row, None without a repo, the number of
    its students in these sections, its sections, as dictionaries with the section and its
    number of students, and whether its repo is of the professor of the given id (is_owned), and
    whether they see its contents (is_visible): who teaches one of them, or owns the repo, but
    not who only coordinates the course. The card shows the main branch of the repo to its
    owner if the course is not hidden, or else the commit of its last section. The professor
    gets a card for each repo of a course that several ones have, and another one for its
    sections without a repo, with the version that its links open (version) """
    counts = CourseSection.student_counts(sections)
    course_counts = Enrollment.course_counts(
        CourseSection.id.in_([section.id for section in sections]))
    entries = {}
    for section in sections:
        repo_course, key = section.course, (section.course_id, section.course_name)
        entry = entries.setdefault(key, { 'repo_course': repo_course,
            'is_owned': repo_course is not None and repo_course.owned_by(professor_id),
            'students': course_counts.get(key, 0), 'sections': [], 'version': None })
        entry['sections'].append({ 'section': section,
            'students': counts.get(section.id, 0) })
    names = [name for _, name in entries]
    repeated = RepoCourse.repeated_names(names) if professor_id else ()
    for (course_id, name), entry in entries.items():
        sections = [row['section'] for row in entry['sections']]
        repo_course = entry['repo_course']
        course, whole = None, entry['is_owned'] and not repo_course.hidden
        entry['is_visible'] = entry['is_owned'] or any(section.is_taught_by(professor_id)
            for section in sections) if professor_id else True
        if professor_id and (course_id is None or name in repeated or names.count(name) > 1):
            entry['version'] = repo_course if whole else current_section(sections)
        if whole:
            course = CourseController.load_course(repo_course)
        entry['course'] = course or CourseController.section_course(
            max(sections, key=lambda section: section.id))
    return [entry for entry in entries.values() if entry['course']]

def get_index():
    """ Get the home page of the logged user: the study plans where they are a student, the courses
    that they prepared and the sections that they teach (professors), the courses where they are
    enrolled, and the open sections where they may enroll, with the complementary and the free
    courses in lists of their own """
    user = flask.session.get('user')
    user_id = User.logged_id()
    professor = bool(user_id) and has_role('professor')
    plans, lists = [], { name: [] for name in PROFESSOR_LISTS + STUDENT_LISTS }
    hidden_courses = 0
    if user_id:
        admission = Admission(user_id)
        students = StudentSections.of_user(user_id)
        plans = student_plans(user_id, students)
        if professor:
            lists.update(professor_lists(user_id))
        lists.update(student_lists(students, admission, plans))
        # A professor who studies nothing misses no course
        hidden_courses = admission.hidden_count() if plans or not professor else 0
    load_instructors([entry['course'] for entries in lists.values() for entry in entries])
    it = {
        'user': user if user_id else None,
        'breadcrumbs': [
        ],
        # The study plans of the careers of the user (StudentPlan), each one in a tab
        'plans': plans,
        'attempt_states': ATTEMPT_STATES,
        'days': day_names(),
        # Cards of the courses of each list. The ones of the professors are None for others
        **lists, **({} if professor else dict.fromkeys(('prepared_courses', 'taught_courses'))),
        # The grade of the user in each of the courses where they are enrolled, in the section of
        # their grades, which the course page shows, as {name: grade_summary()}
        'grades': { entry['course'].name: course_grade(entry['course'])
            for name in STUDENT_LISTS for entry in lists[name]
            if 'shown_section' in entry },
        # How many courses the user does not find because they are not in their study plans
        'hidden_courses': hidden_courses,
        # The id of the tab that is selected: the first one with courses. The script of the page
        # selects another one if the URL or the browser tells it
        'selected_list': [*(name for name in PROFESSOR_LISTS if lists[name]),
            *(plan.id for plan in plans), *(name for name in STUDENT_LISTS if lists[name]),
            'enrolled_courses'][0],
        'courses_per_page': COURSES_PER_PAGE,
        'sections_per_page': SECTIONS_PER_PAGE,
        'scripts': [
            '<script src="/js/user/repos.js" type="module" async="async"></script>',
            '<script src="/js/courses/courses.js" type="module" async="async"></script>',
            '<script src="/js/site.js" type="module" async="async"></script>',
        ],
    }
    return flask.render_template('courses.html', it=it)

def professor_lists(user_id: int) -> dict:
    """ Return the cards of the lists of a professor: the courses of their repos, the sections that
    they teach, and the courses that they coordinate or coordinated, with all the sections of their
    terms """
    lists = { 'prepared_courses': prepared_entries(RepoCourse.prepared_by(user_id)),
        'taught_courses': section_entries(CourseSection.taught_by(user_id), user_id),
        'coordinated_courses': section_entries(coordinated_sections(user_id), user_id) }
    add_teams(lists['taught_courses'] + lists['coordinated_courses'], user_id)
    return lists

def student_lists(students: list, admission: Admission, plans: list) -> dict:
    """ Return the cards of the lists of a student, from their sections (StudentSections of each
    course), what they may take, and their study plans (StudentPlan): the courses where they are
    enrolled, the ones with open sections where they may enroll, and the complementary and the free
    ones of both. Who takes sections of two kinds of a course at once has it with their other
    courses """
    enrolled, available = ({ name: [] for name in STUDENT_LISTS } for _ in range(2))
    for student in students:
        names = { section.home_list(is_enrolled=True) for section in student.at_once }
        enrolled[names.pop() if len(names) == 1 else 'enrolled_courses'].append(student)
    for section in CourseSection.available_to(admission.user_id, admission.condition()):
        available[section.home_list(is_enrolled=False)].append(section)
    return { name: enrolled_entries(enrolled[name])
        + available_entries(available[name], admission, plans) for name in STUDENT_LISTS }

def available_entries(sections: list, admission: Admission, plans: list) -> list:
    """ Return the cards of the courses of the open sections, as section_entries(), each section
    with whether it is reserved for other careers (is_reserved), and the codes of the requisites of
    its course that the user lacks in the study plan of theirs that asks for the fewest (lacking),
    which never stop them """
    entries = section_entries(sections)
    for row in (row for entry in entries for row in entry['sections']):
        section = row['section']
        lacking = [codes for plan in plans if section.enrolls_by_plan
            and (codes := plan.lacking(section.offered_course_id)) is not None]
        row['lacking'] = min(lacking, key=len, default=[])
        row['is_reserved'] = admission.obstacle(section) == RESERVED
        # Who may enroll in the section reads its letter before (syllabi/syllabus_reader.py)
        row['reads_letter'] = not row['is_reserved']
    return entries

def course_grade(course) -> dict:
    ''' Return the grade of the logged user in the course (vyg.Course), in the section of their
    grades, which the course page shows (grade_of()), for the card of the course '''
    _, section, code = CourseController.course_view(course.name)
    return CourseController.grade_of(course, section, code,
        Progress.load(course.name, code))[2]

def section_grade(section: CourseSection) -> dict | None:
    """ Return the grade of the logged user in the section, one of the two that they take at once,
    or None if its version of the course cannot be loaded """
    course = CourseController.section_course(section)
    if not course:
        return None
    code = section_code(section)
    return CourseController.grade_of(course, section, code, Progress.load(course.name, code))[2]

def enrolled_entries(students: list) -> list:
    """ Return the cards of the courses where the user is enrolled, from their sections
    (StudentSections of each course), as section_entries(), each one with the version of the section
    that the course page shows them (shown_section), the two that they take at once with their grade
    in each one (sections, only when they are two), whether they enrolled by themselves in each one,
    so they may withdraw (self_enrolled), and the next one (next_section), where they take the
    course again once it starts, or None """
    courses = { student.shown.course_name: student for student in students }
    entries = section_entries([student.shown for student in students])
    for entry in entries:
        student = courses[entry['course'].name]
        entry['shown_section'] = student.shown
        entry['self_enrolled'] = student.enrollments[student.shown.id].self_enrolled
        entry['sections'] = [{ 'section': section, 'grade': section_grade(section),
            'self_enrolled': student.enrollments[section.id].self_enrolled }
            for section in student.at_once] if student.other() else []
        entry['next_section'] = student.next_section()
    return entries
