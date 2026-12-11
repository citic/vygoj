""" The folder of a material (a problem, or a page) in the version of its course: a commit of its
professor repo, read from the objects of its clone (repos/git_tree.py) """
import posixpath

import vyg
from repos.git_tree import GitTree, TreeEntry, join_path, normal_path


def material_path(material: vyg.Material) -> str | None:
    """ Return the folder of the material relative to the root of the repo of its course, joining
    the folders of the materials that contain it (e.g. intro/sum, or '' for the root), or None if it
    goes out of the repo or a folder is not a text. Folders come from the configuration file of the
    repo, written by its professor, so a folder such as ../.. or /etc never leaves the repo """
    folders = []
    while material.get_parent() is not None:
        if not isinstance(material.folder, str):
            return None
        folders.append(material.folder)
        material = material.get_parent()
    return normal_path(posixpath.join('', *reversed(folders)))

def course_tree(course: vyg.Course) -> GitTree:
    """ Return the files of the version of the course that was loaded: the commit of its professor
    repo, in the clone of its folder. Raise ValueError if the course has no commit """
    return GitTree(course.folder, course.commit)

class MaterialFolder:
    """ The files of the folder of a material in the version of its course. Paths given to its
    methods are relative to the folder, e.g. tests/input001.txt, as the warnings of the professor
    show them """

    def __init__(self, material: vyg.Material, tree: GitTree, path: str):
        """ The folder of the material is a normal path in the tree, e.g. material_path() """
        self.material = material
        self.tree = tree
        self.path = path

    def entries(self, folder: str = '') -> dict:
        """ Return the entries of the folder, as {name: TreeEntry} (GitTree.entries()) """
        return self.tree.entries(join_path(self.path, folder))

    def entry(self, path: str) -> TreeEntry | None:
        """ Return the entry of the path, or None if it does not exist """
        return self.tree.entry(join_path(self.path, path))

    def loadable(self, path: str, max_size: int) -> TreeEntry | None:
        """ Return the entry of the path if it is a regular file of up to max_size bytes, or else
        None. A symbolic link or a larger file gets a warning for the professor; a missing file or
        a folder does not """
        entry = self.entry(path)
        if entry is None or entry.kind not in ('file', 'link'):
            return None
        if entry.kind == 'link':
            self.material.add_warning('symbolic_link', {'file': path})
            return None
        if entry.size > max_size:
            self.material.add_warning('too_big', {'file': path, 'size': max_size})
            return None
        return entry

    def read_text(self, path: str, max_size: int) -> str:
        """ Return the text of a file of the folder, or an empty string if it cannot be loaded
        (see loadable()). A file that is not UTF-8 gets the replacement character (U+FFFD) for its
        invalid bytes, and a warning for the professor, so one file never breaks the material.
        Line endings are read as \n, also \r\n and \r, as Python reads text files """
        entry = self.loadable(path, max_size)
        if entry is None:
            return ''
        content = self.tree.read(entry)
        try:
            text = content.decode('utf-8')
        except UnicodeDecodeError:
            self.material.add_warning('not_utf8', {'file': path})
            text = content.decode('utf-8', errors='replace')
        return text.replace('\r\n', '\n').replace('\r', '\n')

    def prefetch(self, paths: list):
        """ Read the files of the paths at once (GitTree.prefetch()), whose sizes the caller
        checked """
        self.tree.prefetch([entry for entry in map(self.entry, paths) if entry])
