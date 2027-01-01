""" The files that a configuration file of a repo includes, {"include": "courses/progra1.yaml"}: the
courses and concept maps of a catalog (courses/course_config.py), and the ones of the curriculum of
a study plan (outlines/plans_file.py and curriculum_file.py). Each included file has the object that
takes the place of its include, and its path, as every path of a repo, is relative to its root.

Repos are untrusted, so an included file follows the rules of the configuration files
(config_file.py), and more: it is a .json or .yaml file inside the repo, and a configuration file
includes up to a number of files, of up to MAX_SIZE bytes together with it, the limit of that file
alone, so splitting it never makes it more expensive to read """

from config_file import MAX_SIZE, ConfigError, read_object
from repos.git_tree import GitTree, normal_path

# Extensions of the included files, which tell their format
INCLUDE_EXTENSIONS = ('.json', '.yaml')

def is_include(value) -> bool:
    """ True if the value is an include of a file, valid or not """
    return isinstance(value, dict) and 'include' in value

def include_path(entry: dict) -> str | None:
    """ Return the path of the file of an include, {"include": path}, normal and relative to the
    root of the repo, or None if the entry has other keys, or the path is not a file inside the repo
    with an extension of INCLUDE_EXTENSIONS """
    path = normal_path(entry['include']) if len(entry) == 1 else None
    return path if path and path.endswith(INCLUDE_EXTENSIONS) else None

class ConfigIncludes:
    """ Reads the files that a configuration file includes, within the limits of all of them """

    def __init__(self, tree: GitTree, size: int, max_files: int):
        """ tree has the files of the commit of the repo, size is the one of the configuration file
        in bytes, and max_files the most files that it includes """
        self.tree = tree
        self.max_files = max_files
        # The files included so far, and the bytes that the next ones may have
        self.count = 0
        self.room = MAX_SIZE - size

    def read(self, includes: dict, errors: dict) -> dict:
        """ Return the objects of the files of the includes, as {key: object}, and put the error of
        each one that cannot be used in errors, as {key: code}. The files are chosen by their paths
        and sizes, with the ones that were included before, and then read with a single git
        process. Raise GitError if git fails """
        paths = {}
        for key, entry in includes.items():
            path = include_path(entry)
            if path is None:
                errors[key] = 'invalid_include'
            elif self.count == self.max_files:
                errors[key] = 'too_many_includes'
            else:
                self.count += 1
                paths[key] = path
        entries = {}
        for key, path in paths.items():
            entry = self.tree.entry(path)
            if entry is None:
                errors[key] = 'missing_file'
            # Symbolic links are never followed, also to files of the repo
            elif entry.kind != 'file':
                errors[key] = 'not_file'
            elif entry.size > self.room:
                errors[key] = 'too_big'
            else:
                self.room -= entry.size
                entries[key] = entry
        self.tree.prefetch(list(entries.values()))
        objects = {}
        for key, entry in entries.items():
            try:
                objects[key] = read_object(self.tree, entry, paths[key])
            except ConfigError as error:
                errors[key] = error.code
        return objects
