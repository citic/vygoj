""" Classes for courses, sections, pages, questions, and problems """
import threading
import flask
from flask import current_app as app
import vyg
from courses.course_section import (NO_SECTION_CODE, CourseSection, Enrollment, current_section,
    newest_open_section, newest_section, section_code, section_labels)
from courses.assessment_scheme import AssessmentScheme
from courses.concept_map import ConceptMap
from courses.course_contents import list_materials
from courses.contents_view import contents_view
from courses.course_viewer import CourseViewer, hides_drafts, owns_version
from courses.instructor import load_instructors
from courses.material_dates import CourseDates
from courses.material_points import course_drafts, course_values, weights_of
from courses.repo_course import RepoCourse, is_course_name, parse_courses
from courses.rubric import concepts_rubric
from courses.section_team import add_teams, coordinated_sections
from courses.student_concepts import StudentConcepts
from courses.student_dates import dates_for
from courses.student_sections import StudentSections
from courses.student_tasks import StudentTasks
from profiles.progress_charts import mastery_chart
from repos.disk_space import DiskReport
from repos.git_repo import COMMIT_PATTERN, GitError
from repos.professor_repo import CloneError, CourseRepo
from repos.student_repo import StudentRepo
from reports import Reports
from users import Progress, User, has_role

# Versions of a course kept in the cache of each worker: the last pull of the main branch of its
# repo and the commits of its sections. The oldest one loaded is dropped first
MAX_CACHED_VERSIONS = 8
# Courses in each page of a list of the home page, and sections of a course beyond which its card
# splits them in pages of this size, with a search (static/js/courses/courses.js)
COURSES_PER_PAGE = 10
SECTIONS_PER_PAGE = 10

# The threads of a gunicorn worker share the cache of courses. The lock prevents two threads from
# changing it at once
_cache_lock = threading.Lock()

def empty_course(section: CourseSection) -> vyg.Course:
    """ Return the course that a section of an offer without a repo shows: only its name, and its
    title, as the study plans tell it, without contents nor concepts, so its students have no grades
    in them. Its repo and commit are empty """
    course = vyg.Course({ 'type': 'course', 'name': section.course_name,
        'title': section.offered_course.name }, '')
    course.concept_map = ConceptMap()
    return course

class CourseController:
    """ Manages the courses that professors prepare and that students enter. Each user sees a
    version of a course: the owner of its repo and administrators the main branch of the repo, and
    its students, and the other professors of its sections, the commit of their section
    (section_controller.py) """
    # Cache of the loaded courses, as {(id of the RepoCourse, commit): vyg.Course}, since several
    # repos may have a course of the same name. Each gunicorn worker is a
    # separate process with its own cache, so do not read it directly, use load_course(): the
    # commit of the course or of the section tells when a pull or an update in another process
    # changed it. Problems load their files later from the same commit of the clone
    all_courses = {}

    @staticmethod
    def load_course(repo_course: RepoCourse, section: CourseSection = None) -> vyg.Course | None:
        """ Return the course in the last pull of the main branch of its clone, or in the commit
        of the section, from the cache if it has it, with the commit and the repo of that version.
        Return None if it cannot be loaded """
        commit = repo_course.commit if section is None else section.commit
        key = (repo_course.id, commit)
        cached = CourseController.all_courses.get(key)
        if cached:
            return cached
        folder = repo_course.repo.clone().path
        try:
            courses, _ = parse_courses(CourseRepo(folder).read_catalog(commit)[0], folder,
                repo_course.name)
            course = courses.get(repo_course.name)
        except CloneError:
            app.logger.warning('could not read the courses of %s in %s', folder, commit)
            return None
        except (GitError, ValueError):
            app.logger.exception('could not read the courses of %s in %s', folder, commit)
            return None
        if course:
            course.commit, course.repo = commit, repo_course.repo_path()
            CourseController.cache(key, course)
        return course

    @staticmethod
    def section_course(section: CourseSection) -> vyg.Course | None:
        """ Return the course of the section in the version that it shows (load_course()), or None
        if it cannot be loaded, or an empty one without a repo (empty_course()) """
        if section.course is None:
            return empty_course(section)
        return CourseController.load_course(section.course, section)

    @staticmethod
    def cache(key: tuple, course: vyg.Course):
        """ Keep the course in the cache, with up to MAX_CACHED_VERSIONS versions of its row """
        with _cache_lock:
            cache = CourseController.all_courses
            cache[key] = course
            versions = [other for other in cache if other[0] == key[0]]
            for old in versions[:-MAX_CACHED_VERSIONS]:
                del cache[old]

    @staticmethod
    def load_all_courses() -> list:
        """ Return every course that can be loaded, e.g. for the archives of the activity log: the
        main branch of its repo, or the commit of its last section if the main branch does not
        have it anymore (hidden). The courses that several repos have come once for each repo """
        courses = []
        for repo_course in RepoCourse.all_courses():
            course = None if repo_course.hidden else CourseController.load_course(repo_course)
            if course is None:
                section = newest_section(CourseSection.course_id == repo_course.id)
                course = section and CourseController.load_course(repo_course, section)
            if course:
                courses.append(course)
        return courses

    @staticmethod
    def find_course(name: str, to_enter: bool = True) -> vyg.Course | None:
        """ Return the course of the given name in the version that the logged user sees, if they
        may enter it (to_enter), or see its card (e.g. its image), or else None, as if it did not
        exist. The owner of a repo with the course sees its main branch, its students the commit of
        their section, the professors of its sections who do not own a repo the commit of one of
        theirs, administrators the main branch, and users who may enroll the card of its last open
        section. A hidden course is seen in the commit of a section """
        return CourseController.find_course_version(name, to_enter)[0]

    @staticmethod
    def find_course_version(name: str, to_enter: bool = True) -> tuple:
        """ Return the course of the given name in the version that the logged user sees, as
        find_course(), and the code of the section of their solutions to its problems in their
        student repo: the code of their section if they see the course as its student, or else
        NO_SECTION_CODE (its professors, administrators, and managers of a hidden course, who run
        its problems without being enrolled). Their grades and answers are in that section too.
        Return (None, None) if they may not see it """
        course, _, code = CourseController.find_section_version(name, to_enter)
        return (course, code) if course else (None, None)

    @staticmethod
    def find_section_version(name: str, to_enter: bool = True) -> tuple:
        """ Return the course of the given name in the version that the logged user sees, as
        find_course_version(), the section whose commit they see (None for the last pull of the
        main branch), and the code of the section of their solutions. Return (None, None, None) if
        they may not see it """
        return load_view(*CourseController.course_view(name, to_enter))

    @staticmethod
    def course_view(name: str, to_enter: bool = True) -> tuple:
        """ Return which version of the course of the given name the logged user sees, as
        find_course_version() explains, without loading it: its row (None in a section without a
        repo), the section whose commit they see (None for the last pull of the main branch), and
        the code of the section of their solutions, which is only None if they may not see it, as
        the others then: (None, None, None). Who teaches a section of
        the course sees it as its professor, also if they were a student of another one before, and
        so does who owns the repo of the section where they are enrolled. Who only has the course
        in another repo is a student of that section, until they choose their repo """
        if not flask.session.get('user') or not is_course_name(name):
            return None, None, None
        viewer = CourseViewer(name)
        student = None if viewer.taught else StudentSections.of_course(viewer.user_id, name)
        if student and not (viewer.owns(student.shown) and not student.shown.course.hidden):
            return student.shown.course, student.shown, section_code(student.shown)
        version = viewer.usual_version()
        if version is None and not to_enter:
            version = newest_open_section(name)
        return version_view(version)

    @staticmethod
    def section_code_of(name: str) -> str | None:
        """ Return the code of the section of the solutions and grades of the logged user in the
        course of the given name, in the version that the page shows (shown_view()), but without
        loading the course, e.g. for the activity log, or None if they may not enter it """
        return shown_view(name)[2]

    @staticmethod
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

    @staticmethod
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

    @staticmethod
    def get_index():
        """ Get the homepage view: the courses that the logged user prepared and the sections that
        they teach (professors), the courses where they are enrolled, and the open sections where
        they may enroll """
        user = flask.session.get('user')
        user_id = User.logged_id()
        professor = bool(user_id) and has_role('professor')
        prepared = taught = coordinated = enrolled = available = []
        if user_id:
            if professor:
                prepared = CourseController.prepared_entries(RepoCourse.prepared_by(user_id))
                taught = CourseController.section_entries(CourseSection.taught_by(user_id),
                    user_id)
                coordinated = CourseController.section_entries(coordinated_sections(user_id),
                    user_id)
                add_teams(taught + coordinated, user_id)
            enrolled = enrolled_entries(user_id)
            available = CourseController.section_entries(CourseSection.available_to(user_id))
        disk_report = DiskReport() if user_id and has_role('admin') else None
        report_severity, report_count = Reports.summary(disk_report) if disk_report else (None, 0)
        lists = { 'prepared_courses': prepared, 'taught_courses': taught,
            'coordinated_courses': coordinated, 'enrolled_courses': enrolled,
            'available_courses': available }
        load_instructors([entry['course'] for entries in lists.values() for entry in entries])
        it = {
            'user': user if user_id else None,
            'breadcrumbs': [
            ],
            # Cards of the courses of the repos of the professor, None for other users
            'prepared_courses': prepared if professor else None,
            # Cards of the courses with the sections that the professor teaches, None for others
            'taught_courses': taught if professor else None,
            # Cards of the courses that the professor coordinates or coordinated, with all the
            # sections of their terms
            'coordinated_courses': coordinated,
            # Cards of the courses where the user is enrolled, each one with the section that they
            # see, the two that they take at once, and the next one, if any
            'enrolled_courses': enrolled,
            # The grade of the user in each of those courses, in the section of their grades,
            # which the course page shows, as {name: grade_summary()}
            'grades': { entry['course'].name: CourseController.course_grade(entry['course'])
                for entry in enrolled },
            # Cards of the courses with the open sections where the user may enroll
            'available_courses': available,
            # The id of the list of courses whose tab is selected: the first one with courses. The
            # script of the page selects another one if the URL or the browser tells it
            'selected_list': next((name for name, entries in lists.items() if entries),
                'enrolled_courses'),
            'courses_per_page': COURSES_PER_PAGE,
            'sections_per_page': SECTIONS_PER_PAGE,
            # The student repos near full and the free space of the disk, which administrators are
            # warned about, None for other users
            'disk_report': disk_report,
            # The worst severity of the reports of the administrators (ok, warning, or error), the
            # color of their Reports tile, None for other users, and how many reports there are,
            # the number of its badge
            'report_severity': report_severity,
            'report_count': report_count,
            'scripts': [
                '<script src="/js/user/repos.js" type="module" async="async"></script>',
                '<script src="/js/courses/courses.js" type="module" async="async"></script>',
                '<script src="/js/site.js" type="module" async="async"></script>',
            ],
        }
        return flask.render_template('courses.html', it=it)

    @staticmethod
    def course_grade(course) -> dict:
        ''' Return the grade of the logged user in the course (vyg.Course), in the section of their
        grades, which the course page shows (grade_of()), for the card of the course '''
        _, section, code = CourseController.course_view(course.name)
        return CourseController.grade_of(course, section, code,
            Progress.load(course.name, code))[2]

    @staticmethod
    def grade_of(course, section, code: str, grades: dict, user_id: int = None) -> tuple:
        ''' Return the concepts of the course with the assessments of the logged user, or of the
        user of the given id (e.g. the one of a résumé), in the
        section of the given code (StudentConcepts), the components that the professor added to
        the assessment scheme of the section with their grades of the user (StudentTasks), and
        their grade in the
        section, from their grades in its problems and pages, weighed by that scheme, or by the
        defaults without section (the professor and administrators see the course without one).
        The concepts are not queried without concepts in the map '''
        scheme = AssessmentScheme.of_section(section)
        user_id = user_id or User.logged_id()
        concepts = StudentConcepts(course, user_id, code, concepts_rubric(scheme))
        tasks = StudentTasks(scheme, user_id, course.name, code)
        weights = weights_of(CourseController.material_values(course))
        return concepts, tasks, concepts.grade(grades, weights,
            scheme.component_weights(), scheme.component_names(), tasks.component_grades())

    @staticmethod
    def material_values(course) -> dict:
        ''' Return the points and weights of the problems and pages of the course that the course
        page lists, as {name: MaterialValue} '''
        return course_values(course, [material for _, material
            in list_materials(course.contents)])

    @staticmethod
    def neighbors(material, code: str, unopened: frozenset = frozenset()) -> tuple:
        ''' Return the problems or pages before and after the given one in its course, as
        (number, material) in the order of the course page, or None at the ends of the course,
        without the drafts if the logged user, whose solutions are in the section of the given
        code, does not see them, nor the ones of the given names, which they may not open now
        (MaterialAccess.unopened()) '''
        course = material.get_course()
        hidden = unopened | (course_drafts(course) if hides_drafts(course, code)
            else frozenset())
        materials = list_materials(course.contents, hidden=hidden)
        names = [item.name for _, item in materials]
        if material.name not in names:
            return None, None
        index = names.index(material.name)
        previous = materials[index - 1] if index > 0 else None
        following = materials[index + 1] if index + 1 < len(materials) else None
        return previous, following

    @staticmethod
    def chosen_version(name: str, code: str) -> CourseSection | RepoCourse | None:
        ''' Return the version of the course of the given name that the URL chooses, a section
        (?section=<id>) or the last pull of a repo that has the course (?repo=<id>), or None: only
        the professors of the course and administrators choose one, whose solutions have no section
        (the given code, as find_course_version() returns it), and who does not own the repo of a
        section only one that they teach (CourseViewer). The students see their section, whatever
        the URL says, unless they choose a version of a repo of theirs '''
        section_id = flask.request.args.get('section', type=int)
        repo_id = flask.request.args.get('repo', type=int)
        if section_id is None and repo_id is None:
            return None
        viewer = CourseViewer(name)
        version = (viewer.find_repo(repo_id) if section_id is None
            else viewer.find_section(section_id))
        return version if version and (code == NO_SECTION_CODE or viewer.owns(version)) else None

    @staticmethod
    def page_version(name: str) -> tuple:
        ''' Return the course of the given name in the version that its page shows, its section, and
        the code of the section of the solutions of the logged user, as shown_version(), and the
        sections that the user may choose. The professors of the course and administrators, who see
        it without being enrolled, choose one (?section=<id>, chosen_version()) to see the version
        of the course and the dates of its students, with their own grades. If it cannot be
        loaded, they see the course without choosing. The students see their section, whatever the
        URL says '''
        course, section, code = shown_version(name)
        if not course:
            course, section, code = CourseController.find_section_version(name)
        if not course or code != NO_SECTION_CODE:
            return course, section, code, []
        return course, section, code, CourseViewer(name).sections()

    @staticmethod
    def get_course(course_name: str):
        ''' User clicked a course '''
        course, section, code, sections = CourseController.page_version(course_name)
        if not course: # TODO(i): and user logged in
            flask.abort(404)
        grades = Progress.load(course.name, code)
        concepts, tasks, grade = CourseController.grade_of(course, section, code, grades)
        viewer = CourseViewer(course_name)
        teaches = bool(sections and section in viewer.taught)
        # The repo whose last pull the page shows, for who chooses, when it shows no section
        whole = RepoCourse.of_version(course) if section is None else None
        at_once = choosable_sections(section, code)
        return flask.render_template('course.html', it={
            'user': flask.session.get('user'),
            'breadcrumbs': [
                { 'href': f"/course/{course.name}", 'text': course.name },
            ],
            # The table of the contents, with the dates of the student or of the section, or the
            # plan of the course without one. Only the professor who owns the course sees which
            # concepts its map lacks
            **contents_view(dates_for(course, section,
                None if code == NO_SECTION_CODE else User.logged_id()), section, grades,
                hides_drafts(course, code), checked=owns_version(course)),
            # The code of the section, and the sections that the user may choose, none for a
            # student, with their labels
            'section_code': section_code(section) if section else None,
            'sections': sections,
            # The two sections that a student takes at once, who chooses one, none for others
            'at_once': at_once,
            'section_labels': section_labels(sections or at_once),
            # The rows of the course that the user may choose without a section too, as the last
            # pull of each repo left it, with the names of their repos, and the one that the page
            # shows, if any
            'whole_courses': viewer.whole_choices() if code == NO_SECTION_CODE else [],
            'whole_course': whole,
            # The version that the links to the problems and pages keep, none for a student: the
            # section, or the repo that the URL chooses
            'chosen': (section or (whole if 'repo' in flask.request.args else None)
                if code == NO_SECTION_CODE else None),
            # Whether the user is a professor of the section that the page shows, who opens the page
            # of the section, and sets its deadlines by hand
            'teaches': teaches,
            'edits_deadlines': teaches,
            # The plan of the version of the section, which the user who chose it may see instead
            'plan': CourseDates(course, None) if section and sections else None,
            'scripts': [
                '<script src="/js/course/course.js" type="module" async="async"></script>',
                '<script src="/js/site.js" type="module" async="async"></script>',
            ],
            # The problem where the user ran new code last, where the course page scrolls to
            'last_problem': (CourseController.last_problem(course.name, code) if course.repo
                else None),
            # The grade of the logged user in the section, which the summary of the course shows
            'grade': grade,
            # The table of the concepts of the map with the assessments of the logged user, read
            # only, for the Concepts tab, or None if the map has no concepts. The professor and
            # administrators, who see the course without a section, have no assessments: they see
            # the map as the students do
            'concepts': concepts.table() if concepts.has_concepts() else None,
            # How many concepts the student mastered each week of their section, above the table, or
            # None without assessments
            'mastery': mastery_chart(section, concepts) if section and code != NO_SECTION_CODE
                else None,
            # The components of tasks of the scheme of the section with the grades of the logged
            # user, read only, for the Others tab, or None if the scheme has none with tasks
            'tasks': tasks.table(has_catalog=bool(course.repo)) if tasks.has_tasks() else None,
        })

    @staticmethod
    def last_problem(course_name: str, code: str) -> str | None:
        ''' Return the problem of the course whose solution the logged user changed last in the
        section of the given code, from their student repo, or None. A failure is logged, and the
        course page does not scroll '''
        user = flask.session.get('user')
        if not user:
            return None
        try:
            return StudentRepo(user.get('email')).last_problem(course_name, code)
        except (GitError, OSError, ValueError):
            app.logger.exception('could not find the last problem of %s', course_name)
            return None

def shown_view(name: str) -> tuple:
    """ Return which version of the course of the given name its pages show to the logged user,
    without loading it, as CourseController.course_view(): the one that the URL chooses
    (CourseController.chosen_version()), or else the one that they see without choosing """
    view = CourseController.course_view(name)
    version = CourseController.chosen_version(name, view[2]) if view[2] else None
    return version_view(version) if version else view

def version_view(version: CourseSection | RepoCourse | None) -> tuple:
    """ Return the version of a course that a professor or an administrator sees, a section or the
    last pull of a repo, as CourseController.course_view(), or (None, None, None) without it """
    if version is None:
        return None, None, None
    if isinstance(version, CourseSection):
        return version.course, version, NO_SECTION_CODE
    return version, None, NO_SECTION_CODE

def shown_version(name: str) -> tuple:
    """ Return the course of the given name in the version that its pages show to the logged user
    (shown_view()), its section, and the code of the section of their solutions, as
    CourseController.find_section_version(). Its problems and pages, and everything that their
    scripts and forms ask for, take their version from here, so all of them are the same one.
    Return (None, None, None) if the user may not see it, or if the version of the chosen section
    cannot be loaded: another one in its place would judge their solutions """
    return load_view(*shown_view(name))

def file_version(name: str, to_enter: bool = True) -> tuple:
    """ Return the course of the given name in the version whose media files the logged user gets,
    as CourseController.find_section_version(). The HTML of a statement or page is the same one for
    every section that shows its commit, so the URLs of its files have the commit
    (?commit=<commit>, sanitize_html()) instead of a section. Only the professors of the course and
    administrators choose with it, and only the commit of a version that they may choose
    (CourseViewer.find_commit()): any other one gives the version that they see without
    choosing. The students get the files of the version of their section, whatever the URL says.
    Without to_enter, for the images of the card of the course, the commit may also be the one of
    an open section, where the user may enroll """
    view = CourseController.course_view(name, to_enter)
    commit = flask.request.args.get('commit', '')
    if view[2] and COMMIT_PATTERN.fullmatch(commit):
        viewer = CourseViewer(name)
        version = viewer.find_commit(commit)
        if version and (view[2] == NO_SECTION_CODE or viewer.owns(version)):
            view = version_view(version)
        elif not to_enter:
            section = newest_open_section(name, commit)
            view = version_view(section) if section else view
    return load_view(*view)

def load_view(repo_course: RepoCourse | None, section: CourseSection | None, code: str) -> tuple:
    """ Return the course of the given row in the commit of the section (None for the last pull),
    the section, and the code of the section of the solutions of the logged user, as
    CourseController.course_view() returns them, or (None, None, None) without course, or if it
    cannot be loaded. The one of a section without a repo has no contents (section_course()) """
    course = (CourseController.section_course(section) if section is not None
        else repo_course and CourseController.load_course(repo_course))
    return (course, section, code) if course else (None, None, None)

def choosable_sections(section: CourseSection | None, code: str) -> list:
    """ Return the two sections that the logged user takes at once, if the given one, whose
    solutions have the given code, is one of them, which they choose in the course page, or an
    empty list if they do not choose """
    if code == NO_SECTION_CODE:
        return []
    student = StudentSections.of_course(User.logged_id(), section.course_name)
    return student.at_once if student.other() else []

def section_grade(section: CourseSection) -> dict | None:
    """ Return the grade of the logged user in the section, one of the two that they take at once,
    or None if its version of the course cannot be loaded """
    course = CourseController.section_course(section)
    if not course:
        return None
    code = section_code(section)
    return CourseController.grade_of(course, section, code, Progress.load(course.name, code))[2]

def enrolled_entries(user_id: int) -> list:
    """ Return the cards of the courses where the user is enrolled, as section_entries(), each
    one with the version of the section that the course page shows them (shown_section), the two
    that they take at once with their grade in each one (sections, only when they are two), whether
    they enrolled by themselves in each one, so they may withdraw (self_enrolled), and the next one
    (next_section), where they take the course again once it starts, or None """
    courses = { student.shown.course_name: student
        for student in StudentSections.of_user(user_id) }
    entries = CourseController.section_entries([student.shown for student in courses.values()])
    for entry in entries:
        student = courses[entry['course'].name]
        entry['shown_section'] = student.shown
        entry['self_enrolled'] = student.enrollments[student.shown.id].self_enrolled
        entry['sections'] = [{ 'section': section, 'grade': section_grade(section),
            'self_enrolled': student.enrollments[section.id].self_enrolled }
            for section in student.at_once] if student.other() else []
        entry['next_section'] = student.next_section()
    return entries
