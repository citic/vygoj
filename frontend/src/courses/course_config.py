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

Repos are untrusted, so an included file follows the rules of the catalog (config_file.py), and
more: it is a .json or .yaml file inside the repo, it cannot include others, but for the concept map
of a course, and the catalog includes up to MAX_INCLUDES files, of up to MAX_SIZE bytes together
with the catalog, the limit of the catalog alone, so splitting a catalog never makes it more
expensive to read. A file of a course that cannot be used leaves out only its course, and the pull
job tells why; the one of a concept map leaves the course without its map, and the pages of its
problems tell why """

from config_file import MAX_SIZE, ConfigError, ConfigFile, read_object
from repos.git_tree import normal_path

# Most files that the catalog of a repo includes
MAX_INCLUDES = 64
# Extensions of the included files, which tell their format
INCLUDE_EXTENSIONS = ('.json', '.yaml')
# Most characters of the key of a course and of the path of its file in the errors of its include,
# which the page of the professor shows
MAX_REPORTED_LENGTH = 120

def include_path(entry: dict) -> str | None:
    """ Return the path of the file of an include of the catalog, {"include": path}, normal and
    relative to the root of the repo, or None if the entry has other keys, or the path is not a
    file inside the repo with an extension of INCLUDE_EXTENSIONS """
    path = normal_path(entry['include']) if len(entry) == 1 else None
    return path if path and path.endswith(INCLUDE_EXTENSIONS) else None

class CourseConfig(ConfigFile):
    """ The configuration file of the root of a repo, with its courses """

    def __init__(self, tree):
        """ tree has the files of the commit of the repo """
        super().__init__(tree)
        # The includes that could not be used, by the key of their course, in the order of the
        # file, as {'course': key, 'file': path, 'error': code}, e.g. 'missing_file'
        self.include_errors = []
        # The files included so far, of up to MAX_INCLUDES, and their bytes
        self.included_files = 0
        self.included_size = 0

    def interpret(self, data: dict) -> dict:
        """ Return the courses of the file, as {key: course}, with the object of the included
        file in the place of each include. The courses of the includes that could not be used are
        left out, and their errors kept in include_errors. Each course is checked when it is made a
        vyg.Course, so a wrong one is skipped without the others. The concept maps of the courses
        are included then (include_concept_maps()) """
        includes = { key: value for key, value in data.items()
            if isinstance(value, dict) and 'include' in value }
        errors = {}
        included = self.read_includes(includes, errors)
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
            if isinstance(course, dict) and isinstance(course.get('concept_map'), dict)
                and 'include' in course['concept_map'] }
        errors = {}
        included = self.read_includes(includes, errors)
        for key, entry in includes.items():
            courses[key]['concept_map'] = included[key] if key in included else ConfigError(
                errors[key], file=str(entry['include'])[:MAX_REPORTED_LENGTH])

    def read_includes(self, includes: dict, errors: dict) -> dict:
        """ Return the objects of the files of the includes, as {key: object}, and put the error of
        each one that cannot be used in errors, as {key: code}. The files are chosen by their paths
        and sizes, with the ones that the catalog included before, and then read with a single git
        process. Raise GitError if git fails """
        paths = {}
        for key, entry in includes.items():
            path = include_path(entry)
            if path is None:
                errors[key] = 'invalid_include'
            elif self.included_files == MAX_INCLUDES:
                errors[key] = 'too_many_includes'
            else:
                self.included_files += 1
                paths[key] = path
        entries = {}
        for key, path in paths.items():
            entry = self.tree.entry(path)
            if entry is None:
                errors[key] = 'missing_file'
            # Symbolic links are never followed, also to files of the repo
            elif entry.kind != 'file':
                errors[key] = 'not_file'
            elif entry.size > MAX_SIZE - self.size - self.included_size:
                errors[key] = 'too_big'
            else:
                self.included_size += entry.size
                entries[key] = entry
        self.tree.prefetch(list(entries.values()))
        objects = {}
        for key, entry in entries.items():
            try:
                objects[key] = read_object(self.tree, entry, paths[key])
            except ConfigError as error:
                errors[key] = error.code
        return objects
