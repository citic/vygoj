""" Base class of all educational materials """
import copy
from abc import ABC as abstract

from vyg.constants import INHERITED_FIELDS, INHERITED_TEST_FIELDS, LANGUAGE_NAMES


# Its attributes are the fields that all the materials of the files of course repos have
class Material(abstract): # pylint: disable=too-many-instance-attributes
    """ A material is any educational resource created by professors to support the learning of
    students in a course. It can be a page, a question, a programming problem, even a course itself.
    """
    # Classes that create() instantiates for each value of the 'type' field in JSON contents
    _subclasses = {}
    # True in the materials whose entries may set fields for the problems inside them
    # (problem_defaults()): courses and sections
    sets_problem_defaults = False

    def __init_subclass__(cls, material_type: str = '', **kwargs):
        """ Register the subclasses that declare their material_type, e.g:
        class Page(Resource, material_type='page'). Registration avoids importing the subclasses
        in this module, which would create a cycle because they import this module """
        super().__init_subclass__(**kwargs)
        if material_type:
            Material._subclasses[material_type] = cls

    def __init__(self, json_dict: dict, parent: 'Material'):
        """ Construct the base part of a Material. json_dict is the dictionary where the values for
        attributes will be loaded from, read from a vygoj.json file or received by network. parent
        is the material that contains this material.
        """
        # Reference to the parent material that contains this material, or None if it is the course
        # It is a private attribute, not serialized to JSON, so it starts with _
        self._parent = parent
        # The type of material: 'course', 'section', 'page', 'question', 'problem'. This field is
        # no needed for the memory objects because the type is inferred from the class. It is kept
        # for the JSON representation of the object.
        self.type = json_dict.get('type', '')
        # The folder where this material is stored, relative to the folder of its parent.
        # Materials can be nested, and folders are joined to form the path of the material in the
        # repo of its course, e.g. 'section/problem_name' (the frontend joins them in
        # material_path() of frontend/src/content/material_folder.py). The folder of a course is
        # its clone instead.
        self.folder = json_dict.get('folder', '')
        # An identification name, such as 'CI0117', 'c_hello_world'. It must be unique within the
        # course. If no name is specified, each kind of material chooses one (default_name())
        self.name = json_dict.get('name', self.default_name(json_dict))
        # A human readable title, such as 'Programming I', 'Hello world'
        self.title = json_dict.get('title', '')
        # When the material opens and closes to the students, as the number of a time unit of the
        # course (Course.time_unit), e.g. 4 for the whole week 4, or a week with a weekday, e.g.
        # '4 wed', or None to take the one of the parent. It opens at the beginning of its start,
        # and closes at the end of its finish. They are relative because a course is offered many
        # times: the frontend finds the dates of each section with its calendar
        # (frontend/src/courses/section_calendar.py). Private, so they are not serialized: clients
        # get dates, not these times
        self._start = json_dict.get('start')
        self._finish = json_dict.get('finish')
        # What happens to the material after it closes, inherited from the parent:
        # 'hidden' means that students cannot open it anymore
        # 'disabled' means that it is shown but read-only
        # 'half' means that students can still solve it, for half of the points
        self._overdue_policy = (json_dict.get('overdue_policy')
            or (parent.get_overdue_policy() if parent else 'disabled'))
        # Allowed programming languages, e.g. ['C', 'C++']. vygoj.json may write them by their
        # extension or name in any case ('cpp', 'python'). It is written by hand, so values that are
        # not the name or extension of a language of VygOJ are ignored. Materials without languages
        # inherit a copy of the parent's ones
        self.languages = ([LANGUAGE_NAMES[language.lower()]
            for language in json_dict.get('languages', [])
            if isinstance(language, str) and language.lower() in LANGUAGE_NAMES]
            or list(parent.languages if parent else []))
        # Address of the folder of a media server with the videos, audio, and images of the content
        # that are not in the repo, inherited from the parent. The frontend checks it before, and
        # joins the relative ones to the one of the parent (check_media_url() of
        # frontend/src/courses/repo_course.py). Private, so it is not serialized: the content
        # that clients get has the whole addresses already
        self._media_url = (json_dict.get('media_url', '')
            or (parent.get_media_url() if parent else ''))
        # Add this material to the course's symbols table, so it can be found by name
        if parent and parent.get_course():
            parent.get_course().add_symbol(self)
        # Problems found in the files of the material while it was loaded, which skipped some of
        # their values, as (code, parameters). Only its professor is told. Private, so it is not
        # serialized: students and backends do not get it
        self._warnings = []
        # Fields that the problems inside this material take unless they set their own, from its
        # entry: INHERITED_FIELDS, and the ones of INHERITED_TEST_FIELDS of tests.default in
        # 'tests'. They are read before the contents, which take them when they are loaded. The
        # frontend checks them before (parse_courses() of frontend/src/courses/repo_course.py)
        self._problem_defaults = (Material.read_problem_defaults(json_dict)
            if self.sets_problem_defaults else {})
        # Materials can be nested, so a material can have a list of contents. Load them
        self.contents = []
        # Notice parent is not used for child materials, because self is the parent for them
        self.load(json_dict.get('contents', []))

    def default_name(self, json_dict: dict) -> str:
        """ Return the name of the material whose entry sets none: its folder. The constructor
        calls it before it registers the material by name in its course, so subclasses that
        override it read the entry, not their own attributes, which are not set yet """
        return json_dict.get('folder', '')

    @staticmethod
    def read_problem_defaults(json_dict: dict) -> dict:
        """ Return the fields of the entry of a course or section that its problems take, e.g.
        {'tools': 'lint', 'tests': {'points': 10}} for
        {'tools': 'lint', 'tests': {'default': {'points': 10}}} """
        defaults = {field: json_dict[field] for field in INHERITED_FIELDS if field in json_dict}
        tests = json_dict.get('tests')
        default_test = tests.get('default') if isinstance(tests, dict) else None
        if isinstance(default_test, dict):
            defaults['tests'] = {field: value for field, value in default_test.items()
                if field in INHERITED_TEST_FIELDS}
        return defaults

    def problem_defaults(self) -> dict:
        """ Return a copy of the fields that the problems inside this material take unless they
        set their own: the ones of its entry and of the entries of the materials that contain it,
        the nearest one first, so a section replaces the values of its course, and a list replaces
        the inherited one whole. The fields of the test cases of files ('tests') are merged field
        by field """
        defaults = self._parent.problem_defaults() if self._parent else {}
        tests = {**defaults.get('tests', {}), **self._problem_defaults.get('tests', {})}
        defaults.update(copy.deepcopy(self._problem_defaults))
        if tests:
            defaults['tests'] = tests
        return defaults

    def load(self, contents: list):
        """ Load the contents of this material that are also materials. """
        # For each entry in the JSON contents list, create a Material object
        for entry in contents:
            self.contents.append(Material.create(entry, self))

    @staticmethod
    def create(json_dict: dict, parent: 'Material'):
        """ Create a Material object from a JSON dictionary entry. """
        material_type = json_dict.get('type', '')
        # If material starts with underscore, it is disabled
        # TODO(jhc): do not load the disabled materials at all
        if material_type.startswith('_'):
            material_type = material_type[1:]
        # A course is the root of the tree, so it cannot be nested in the contents of a material
        material_class = Material._subclasses.get(material_type)
        if material_class is None:
            raise TypeError(f'Unknown material type: {material_type}')
        return material_class(json_dict, parent)

    def add_warning(self, code: str, params: dict):
        """ Keep a problem found in the files of this material, e.g.
        ('invalid_field', {'file': 'info.yaml', 'field': 'max_duration', 'kind': 'number'}) """
        self._warnings.append((code, params))

    def get_warnings(self) -> list:
        """ Returns the problems found in the files of this material, as (code, parameters) """
        return self._warnings

    def get_media_url(self) -> str:
        """ Returns the address of the folder of a media server with the media files of the content
        that are not in the repo, e.g. 'https://media.example.edu/progra1/', or '' without it """
        return self._media_url

    def get_start(self) -> int | str | None:
        """ Returns the time unit of the course when the material opens, e.g. 4 or '4 wed': its own
        one, or else the one of the nearest material that contains it, or None if it is always
        open """
        if self._start is not None:
            return self._start
        return self._parent.get_start() if self._parent else None

    def get_finish(self) -> int | str | None:
        """ Returns the time unit of the course when the material closes, as get_start(), or None
        if it never closes """
        if self._finish is not None:
            return self._finish
        return self._parent.get_finish() if self._parent else None

    def get_own_start(self) -> int | str | None:
        """ Returns the time unit of the course when the material opens that its entry sets, or
        None if it takes the one of the material that contains it (get_start()) """
        return self._start

    def get_own_finish(self) -> int | str | None:
        """ Returns the time unit of the course when the material closes that its entry sets, or
        None if it takes the one of the material that contains it (get_finish()) """
        return self._finish

    def get_overdue_policy(self) -> str:
        """ Returns what happens to the material after it closes: 'hidden', 'disabled', or
        'half' """
        return self._overdue_policy

    def get_course(self) -> 'Material':
        """ Returns the course that contains this material, or None if it is not in a course.
        Course overrides this method to return itself """
        return self._parent.get_course() if self._parent else None

    def get_parent(self) -> 'Material':
        """ Returns the material that contains this one, e.g. its section, or None if it is the
        course """
        return self._parent

    def build_url(self) -> str:
        """ Returns the URL to access this material in the web application """
        # The URL is the concatenation of the course name and my folder
        course_name = f'{self.get_course().name}/' if self._parent else ''
        return f'/{self.type}/{course_name}{self.name}'
