""" Configuration files of course repos: the file in the root of a repo that lists its courses
(courses/course_config.py), the one with the study plans of an academic unit
(outlines/plans_file.py), and the file of each problem folder (problems/problem_config.py).
The questions of pages are written in AsciiDoc instead (pages/question_reader.py). Each one may be
written in JSON or YAML, with any of the names of CONFIG_FILES. ConfigFile finds, reads, and
parses them, and each subclass interprets the object of its kind of file.

Files are read from a commit of the repo (repos/git_tree.py). Repos are written by professors,
so the files are untrusted: only regular files are read (never symbolic links), up to MAX_SIZE,
YAML is read without aliases nor custom tags, and both formats give only JSON values (dicts, lists,
strings, numbers, booleans, and None). Errors that skip a value are kept as warnings, so the
professor can be told """

import json
import re
from abc import ABC as abstract, abstractmethod

import yaml

import vyg
from repos.git_tree import GitTree, TreeEntry

# Names of a configuration file, in the order they are searched. Only the first one found is read
CONFIG_FILES = ('vygoj.json', 'vygoj.yaml', 'info.json', 'info.yaml')
# Names of the file with the list of the study plans of an academic unit and their curricula, in the
# root of a repo (outlines/plans_file.py), in the same order
CURRICULUM_FILES = ('curriculum.json', 'curriculum.yaml')

# Largest size of a configuration file in bytes. YAML is parsed in Python, so larger files would
# keep a server busy, and configuration is written by hand
MAX_SIZE = 1024 * 1024

# Integers that YAML 1.1 reads as octal (010) or base 60 (1:30), but people write as text, e.g.
# the number of a test case (004), which must match its file (input004.txt)
TEXT_INTEGER = re.compile(r'[-+]?(0[0-9_]+|[0-9][0-9_]*(:[0-5]?[0-9])+)')

class ConfigError(Exception):
    """ A configuration file that cannot be used, with the code of its message and its parameters,
    e.g. ('too_big', {'file': 'vygoj.yaml', 'size': 1048576}) """

    def __init__(self, code: str, **params):
        super().__init__(code)
        self.code = code
        self.params = params

class _SafeYamlLoader(yaml.SafeLoader): # pylint: disable=too-many-ancestors
    """ SafeLoader without aliases, whose nested references could expand a small file into a huge
    tree (billion laughs), with dates as plain strings, as JSON writes them, and integers of
    TEXT_INTEGER as strings, as YAML 1.2 reads them """

    def compose_node(self, parent, index):
        """ Reject aliases (*name) before composing their node """
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError('aliases are not allowed')
        return super().compose_node(parent, index)

    def construct_integer(self, node):
        """ Return the integer of the node, or its text if it matches TEXT_INTEGER """
        text = self.construct_scalar(node)
        if TEXT_INTEGER.fullmatch(text):
            return text
        return self.construct_yaml_int(node)

_SafeYamlLoader.add_constructor('tag:yaml.org,2002:timestamp',
    yaml.SafeLoader.construct_yaml_str)
_SafeYamlLoader.add_constructor('tag:yaml.org,2002:int', _SafeYamlLoader.construct_integer)

def find(tree: GitTree, folder: str,
        names: tuple = CONFIG_FILES) -> tuple[str, TreeEntry] | None:
    """ Return the name and entry of the first configuration file of the folder of the tree, with
    one of the given names, or None if it has none. Symbolic links are not configuration files """
    entries = tree.entries(folder)
    return next(((name, entries[name]) for name in names
        if name in entries and entries[name].kind == 'file'), None)

def parse(text: str, filename: str) -> dict:
    """ Return the JSON object of the text of a configuration file, in the format of the extension
    of its name. Raise ConfigError if it is not a valid object """
    try:
        if filename.endswith('.yaml'):
            value = yaml.load(text, Loader=_SafeYamlLoader)
            # Only JSON values: keys become strings, and other types (e.g. !!binary or !!set)
            # raise TypeError. Nesting is bounded as in JSON files
            value = vyg.from_json(json.dumps(value))
        else:
            value = vyg.from_json(text)
    # The parser of YAML raises RecursionError for values nested too deep, and json.dumps() too
    # before Python 3.15
    except (yaml.YAMLError, TypeError, ValueError, RecursionError) as error:
        # The error tells the line and column, but never a path of the server: it parsed a text
        raise ConfigError('invalid_file', file=filename, error=str(error)) from error
    if not isinstance(value, dict):
        raise ConfigError('not_object', file=filename)
    return value

def read_object(tree: GitTree, entry: TreeEntry, filename: str) -> dict:
    """ Return the object of the configuration file of the entry of the tree, named filename in
    errors and parsed in the format of its extension. Raise ConfigError if it is larger than
    MAX_SIZE, or not a valid object """
    if entry.size > MAX_SIZE:
        raise ConfigError('too_big', file=filename, size=MAX_SIZE)
    try:
        text = tree.read(entry).decode('utf-8')
    except UnicodeDecodeError as error:
        raise ConfigError('invalid_file', file=filename, error=str(error)) from error
    return parse(text, filename)

class ConfigFile(abstract):
    """ A configuration file of a folder of a course repo. load() finds and reads the file, and
    gives its object to interpret(), which subclasses implement for their kind of file. Values that
    interpret() skips are kept in warnings """
    # The names of this kind of file
    FILENAMES = CONFIG_FILES

    def __init__(self, tree: GitTree):
        """ tree has the files of the commit of the repo """
        self.tree = tree
        # Name of the file found by load(), e.g. 'info.yaml', or '' if none, and its bytes
        self.filename = ''
        self.size = 0
        # Values skipped by interpret(), as (code, parameters), e.g.
        # ('invalid_field', {'file': 'info.yaml', 'field': 'max_duration', 'kind': 'number'})
        self.warnings = []

    def load(self, folder: str):
        """ Return what interpret() makes of the configuration file of the folder (a normal path
        of the repo, '' for its root), or None if the folder has none. Raise ConfigError if the
        file cannot be read or is not an object, or GitError if git fails """
        found = find(self.tree, folder, self.FILENAMES)
        if found is None:
            return None
        self.filename, entry = found
        self.size = entry.size
        return self.interpret(read_object(self.tree, entry, self.filename))

    def warn(self, code: str, **params):
        """ Keep a warning about a value of the file that was skipped """
        self.warnings.append((code, {'file': self.filename, **params}))

    @abstractmethod
    def interpret(self, data: dict):
        """ Return what this kind of configuration file means, made of its object """
