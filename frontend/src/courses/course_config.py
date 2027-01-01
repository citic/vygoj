""" Configuration file in the root of a professor repo, which lists its courses: an object with a
course per key, e.g. {"progra1": {"type": "course", "name": "CI0112", "contents": [...]}}.
parse_courses() in repo_course.py turns each course into a vyg.Course, and skips the invalid
ones.

A course may be in a file of its own, which the catalog includes (#222):
{"progra1": {"include": "courses/progra1.yaml"}}. The file has the object of the course, and its
paths, as every path of the catalog, are relative to the root of the repo: the included course
takes the place of its include. The concept map of a course, written in the catalog or in the file
of the course, may be in a file of its own too: {"concept_map": {"include":
"courses/progra1-concepts.yaml"}}.

The catalog includes up to MAX_INCLUDES files, with the limits of config_includes.py, and they
cannot include others, but for the concept map of a course. A file of a course that cannot be used
leaves out only its course, and the pull job tells why; the one of a concept map leaves the course
without its map, and the pages of its problems tell why """

from config_file import ConfigError, ConfigFile
from config_includes import ConfigIncludes, is_include

# Most files that the catalog of a repo includes
MAX_INCLUDES = 64
# Most characters of the key of a course and of the path of its file in the errors of its include,
# which the page of the professor shows
MAX_REPORTED_LENGTH = 120

class CourseConfig(ConfigFile):
    """ The configuration file of the root of a repo, with its courses """

    def __init__(self, tree):
        """ tree has the files of the commit of the repo """
        super().__init__(tree)
        # The includes that could not be used, by the key of their course, in the order of the
        # file, as {'course': key, 'file': path, 'error': code}, e.g. 'missing_file'
        self.include_errors = []
        # Reads the included files, ConfigIncludes, since interpret()
        self.includes = None

    def interpret(self, data: dict) -> dict:
        """ Return the courses of the file, as {key: course}, with the object of the included
        file in the place of each include. The courses of the includes that could not be used are
        left out, and their errors kept in include_errors. Each course is checked when it is made a
        vyg.Course, so a wrong one is skipped without the others. The concept maps of the courses
        are included then (include_concept_maps()) """
        self.includes = ConfigIncludes(self.tree, self.size, MAX_INCLUDES)
        includes = { key: value for key, value in data.items() if is_include(value) }
        errors = {}
        included = self.includes.read(includes, errors)
        self.include_errors = [{ 'course': key[:MAX_REPORTED_LENGTH],
            'file': str(includes[key]['include'])[:MAX_REPORTED_LENGTH], 'error': errors[key] }
            for key in includes if key in errors]
        courses = { key: included[key] if key in includes else value
            for key, value in data.items() if key not in errors }
        self.include_concept_maps(courses)
        return courses

    def include_concept_maps(self, courses: dict):
        """ Put the object of the included file in the place of the include of the concept map of
        each course that has one, or the ConfigError of the include that could not be used, with
        its file, which load_concept_map() of courses/concept_map.py tells the professor. The
        catalog has only JSON values, so it cannot have such an error of its own """
        includes = { key: course['concept_map'] for key, course in courses.items()
            if isinstance(course, dict) and is_include(course.get('concept_map')) }
        errors = {}
        included = self.includes.read(includes, errors)
        for key, entry in includes.items():
            courses[key]['concept_map'] = included[key] if key in included else ConfigError(
                errors[key], file=str(entry['include'])[:MAX_REPORTED_LENGTH])
