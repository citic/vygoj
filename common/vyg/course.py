""" Courses, the root of the material tree """
from vyg.resource import Resource


class Course(Resource):
    """
    A course is an abstract structural concept. It is a collection of educative resources
    (materials) designed by professors to help students to learn about a specific subject.
    Do not confuse with a course offering/group, which is an instance of a course, that is an
    educative event, lasting -but not limited to- an academic term where professors and students
    share and build knowledge and skills. A course is compound of materials, a course offering
    is a course with dates and students enrolled in it.

    In a systems perspective, a course is compound of several resources:

    - Attributes: name, title, description, image, banner, startDate, finishDate
    - Instructors (teachers, professors)
    - Students
    - Sections that can be nested
    - Pages that contain grading assignments, such as
      - Questions
      - Programming problems
    - Grades

    A course has four states:

    - Editing: When it is being modified by professors.
    - Future: When it is ready but its start date is coming.
    - Active: When it is being used by students.
    - Finalized: When its finish date passed or professors closed it.
    """
    # The entry of a course may set fields for all of its problems, e.g. the points of test cases
    sets_problem_defaults = True

    def __init__(self, json_dict: dict, folder: str):
        """ Construct this object getting values from the given dictionary """
        # A table of symbols that maps the material names to their objects
        self._symbols = {}
        super().__init__(json_dict, None)
        # Override the folder with the folder of the clone of the repo where courses are stored,
        # e.g. data/user/jhc/pexercises, a bare repo whose commits have the versions of the course
        self.folder = folder
        # Version of the course that was loaded, set by the frontend: the commit of its repo, and
        # the repo as <folder of the user>/<folder of the repo>, e.g. jhc/pexercises. The activity
        # log keeps the version of the problem of each run with them
        # (frontend/src/problems/problem_version.py), and the frontend tells with the repo the
        # courses of the same name of several repos (frontend/src/courses/repo_course.py)
        self.commit = ''
        self.repo = ''
        # The concept map of the course: its concepts in a tree of topics, and the relations
        # between them, which the frontend reads from the concept_map of its entry, and from the
        # ones of the courses that it requires (frontend/src/courses/concept_map.py). None until
        # it is read
        self.concept_map = None
        # The natural languages of the texts of the course (its locales), by their codes of ISO
        # 639-1, the main one first, e.g. ['es', 'en'], which the frontend reads and checks from
        # the locales of its entry (frontend/src/courses/repo_course.py). Empty without them. The
        # programming languages of its problems are its languages
        self.locales = []
        # The unit of the start and finish of the materials, 'week' or 'day', and how many of them
        # the course was planned for, e.g. 16 weeks, or None. The frontend checks them before, and
        # fits the units planned to the weeks of each section
        # (frontend/src/courses/section_calendar.py)
        self.time_unit = json_dict.get('time_unit', 'week')
        self.duration = json_dict.get('duration')
        # Credits of the course in its institution, a number, or None. The frontend checks them
        # before, and shows them in the academic record of the résumé of its students
        self.credits = json_dict.get('credits')
        # Courses may have an allusive image for helping users to identify it. Courses without it
        # show the gavel of VygOJ. vygoj.json is written by hand, so values that are not texts are
        # ignored
        image = json_dict.get('image')
        self.image = image if isinstance(image, str) and image else '/img/logo2.svg'
        # A wide image shown behind the title of the course page
        banner = json_dict.get('banner')
        self.banner = banner if isinstance(banner, str) else ''
        # Professors that created the course, they may be different than professors who teach it
        self.authors = json_dict.get('authors', [])
        # Status of the course: 'editing', 'available', 'enabled', 'disabled'
        # TODO(jhc): is status needed? snapshots make editing unnecessary, available is the default
        # self.status = json_dict.get('status', '')

    def get_course(self) -> 'Course':
        """ A course is the root of the material tree, so it contains itself """
        return self

    def file_url(self, path: str) -> str:
        """ Returns the URL of a file of the course, e.g. its image. A path of this site, such as
        /img/logo2.svg, stays as it is, and a path relative to the course folder, such as
        img/banner.png, is served by the files route of the course, in the commit of this version,
        since each section, and each repo that has the course, may show another one """
        if path.startswith('/'):
            return path
        version = f'?commit={self.commit}' if self.commit else ''
        return f'/course/{self.name}/files/{path}{version}'

    def add_symbol(self, material: 'Material'):
        """ Add this material to the course's symbols table, so it can be found by name """
        if material.name:
            if material.name in self._symbols:
                raise ValueError(f'Material {material.name} duplicated in course {self.name}')
            self._symbols[material.name] = material

    def find_symbol(self, name: str) -> 'Material':
        """ Find a material by its name """
        return self._symbols.get(name)
