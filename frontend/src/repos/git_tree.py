""" The files of a commit of a git repo, read from its objects, without a working tree. The clones
of professor repos are bare (professor_repo.py), and each version of a course is a commit of its
clone: the last pull (main) or the commit of a section. GitTree lists the folders of a commit and
reads its files, so the loaders of courses and problems (config_file.py,
problems/problem_loader.py) and the routes of their images and videos need no files on the disk.
Each folder is listed when it is first needed, or many at once with list_trees(), e.g. the folders
of the problems of a course, whose points are counted without loading them.

Paths are relative to the root of the repo, with / between their parts (e.g. intro/sum/vygoj.json),
and '' is the root. They come from configuration files written by professors and from URLs, so
normal_path() normalizes them and refuses the ones that go out of the repo. Each entry of a folder
has the mode that git keeps: only regular files are read, and symbolic links (whose content is the
path where they point) and submodules are never followed. Repos are untrusted, so a folder whose
tree is larger than MAX_TREE_SIZE is not listed, nor folders whose listing together is larger
than MAX_LISTING_SIZE, names that are not names of files (., .., or with a slash, which a crafted
tree may have) are skipped, and callers check the size of each file in its entry before reading
it """

import dataclasses
import logging
import os
import posixpath

from repos.git_repo import COMMIT_PATTERN, GitRepo

# Bytes of the tree of a folder that is listed, about 20000 entries with names of 20 characters,
# far more than the files of a problem (MAX_PROBLEM_TESTS, MAX_INITIAL_ENTRIES)
MAX_TREE_SIZE = 1024 * 1024
# Bytes of the listing of the folders of list_trees() with every folder inside them, about 80000
# entries, the folders of the problems of a course. A larger listing is skipped, and its folders are
# listed one by one when they are needed
MAX_LISTING_SIZE = 8 * 1024 * 1024
# Bytes of the paths of the folders of list_trees(), which go to git as arguments, and systems
# bound those
MAX_LISTED_PATHS_SIZE = 64 * 1024
# Folders that extract() lists, so a deep tree of folders cannot keep a request busy
MAX_EXTRACTED_FOLDERS = 32
# Kinds of the entries of a folder by their mode in git. Others (e.g. 160000, a submodule) are
# 'other'
KINDS = { '100644': 'file', '100755': 'file', '040000': 'folder', '120000': 'link' }

logger = logging.getLogger(__name__)

@dataclasses.dataclass(frozen=True)
class TreeEntry:
    """ An entry of a folder of a commit: its kind (file, folder, link, or other), its size in
    bytes (0 for folders and others), and the id of its object in the repo """
    kind: str
    size: int
    oid: str

class GitTree:
    """ The files of a commit of a repo. The folders listed and the files read in advance
    (prefetch()) are kept while the object lives, e.g. while a problem is loaded """

    def __init__(self, repo_path: str, commit: str):
        """ Read the commit, a full hash, of the repo in the folder. Raise ValueError if the commit
        is not a full hash """
        if not isinstance(commit, str) or not COMMIT_PATTERN.fullmatch(commit):
            raise ValueError('invalid commit')
        self.repo = GitRepo(repo_path)
        self.commit = commit
        # Entries of the folders listed, as {folder: {name: entry}}
        self._folders = {}
        # Folders listed by list_trees() with every folder inside them, so a folder inside one of
        # them that was not listed does not exist
        self._deep_folders = set()
        # Files read in advance, as {object id: content}
        self._contents = {}
        # Object ids of the trees of the folders, as {folder: id, or None if it is not a folder}
        self._trees = {}

    def entries(self, folder: str) -> dict:
        """ Return the entries of the folder, as {name: TreeEntry} sorted by name, or an empty
        dictionary if it does not exist, it is not a folder, or its tree is larger than
        MAX_TREE_SIZE. Raise GitError if git fails """
        if folder not in self._folders:
            parent = folder.rpartition('/')[0]
            self._folders[folder] = {} if parent in self._deep_folders else self._list(folder)
        return self._folders[folder]

    def list_trees(self, folders: list):
        """ List the folders and every folder inside them with a single git process, so entries()
        returns them without starting one for each, e.g. the folders of the problems of a course
        and their tests folders. Each folder gets the entries that entries() would list on its own,
        also when it does not exist or its tree is larger than MAX_TREE_SIZE. Folders listed
        already, the root (''), and paths with a new line are left to entries(), and so are all
        the folders, with a warning in the log, if their paths are longer than
        MAX_LISTED_PATHS_SIZE together, or their listing is larger than MAX_LISTING_SIZE. Raise
        GitError if git fails """
        folders = sorted({ folder for folder in folders if folder and '\n' not in folder }
            - self._folders.keys())
        if not folders:
            return
        if sum(len(folder.encode()) + 1 for folder in folders) > MAX_LISTED_PATHS_SIZE:
            logger.warning('paths of %d folders of commit %s of %s are too long to be listed at '
                'once', len(folders), self.commit, self.repo.path)
            return
        # -t lists the folders too, also the ones of the paths and the given ones, and
        # GIT_LITERAL_PATHSPECS takes paths as they are, not as patterns, so * or : match
        # themselves
        listing = self.repo.bounded_git('ls-tree', '-r', '-t', '-l', '-z', self.commit, '--',
            *folders, max_output=MAX_LISTING_SIZE, env={ 'GIT_LITERAL_PATHSPECS': '1' })
        if listing is None:
            logger.warning('%d folders of commit %s of %s are too large to be listed at once',
                len(folders), self.commit, self.repo.path)
            return
        self._store_trees(folders, listing)

    def _store_trees(self, folders: list, listing: bytes):
        """ Keep the entries of the folders and of every folder inside them from their listing
        by ls-tree -r -t (list_trees()). Folders that are not trees have no entries, as in
        _list() """
        # Paths are listed in the order of the tree, so a folder comes before its entries. Entries
        # of the folders of the paths (e.g. intro for intro/sum) are only some of theirs
        deep_folders = set(folders)
        trees, found = {}, { folder: {} for folder in folders }
        for path, entry in listed_entries(listing):
            folder, _, name = path.rpartition('/')
            if entry.kind == 'folder':
                trees[path] = entry.oid
            if folder in deep_folders and is_name(name):
                found[folder][name] = entry
                if entry.kind == 'folder':
                    deep_folders.add(path)
                    found[path] = {}
        sizes = self._object_sizes(trees[folder] for folder in deep_folders if folder in trees)
        for folder in deep_folders:
            if folder not in trees:
                found[folder] = {}
            elif sizes.get(trees[folder], MAX_TREE_SIZE + 1) > MAX_TREE_SIZE:
                logger.warning('folder %s of commit %s of %s is too large to be listed', folder,
                    self.commit, self.repo.path)
                found[folder] = {}
        self._folders.update(found)
        self._deep_folders |= deep_folders

    def _object_sizes(self, oids) -> dict:
        """ Return the sizes of the objects of the repo with the given ids, as {oid: bytes}, read
        by a single git process. Missing objects are not returned. Raise GitError if git fails """
        oids = sorted(set(oids))
        if not oids:
            return {}
        output = self.repo.git('cat-file', '--batch-check',
            stdin=''.join(f'{oid}\n' for oid in oids))
        # Each line is '<oid> <type> <size>', or '<oid> missing'
        sizes = {}
        for line in output.splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[2].isdigit():
                sizes[parts[0]] = int(parts[2])
        return sizes

    def folder_id(self, folder: str) -> str | None:
        """ Return the id of the object of the tree of the folder ('' for the root), which changes
        when any file inside it or inside its folders changes, or None if it is not a folder.
        Raise GitError if git fails """
        # A listed folder has its id already, and the entry of a folder in its parent has it too
        if folder not in self._trees:
            if folder:
                parent, _, name = folder.rpartition('/')
                entry = self.entries(parent).get(name)
                self._trees[folder] = entry.oid if entry and entry.kind == 'folder' else None
            else:
                tree = self._tree(folder)
                self._trees[folder] = tree[0] if tree else None
        return self._trees[folder]

    def entry(self, path: str) -> TreeEntry | None:
        """ Return the entry of the path, or None if it does not exist """
        folder, _, name = path.rpartition('/')
        return self.entries(folder).get(name)

    def read(self, entry: TreeEntry) -> bytes:
        """ Return the content of the file of the entry, whose size the caller checked. Raise
        GitError if git fails """
        content = self._contents.get(entry.oid)
        if content is None:
            content = self.repo.git('cat-file', 'blob', entry.oid, output='bytes')
        return content

    def prefetch(self, entries: list):
        """ Read the files of the entries with a single git process, so read() returns them
        without starting one for each: a problem may read hundreds of files. The caller checked
        their sizes. Raise GitError if git fails """
        oids = sorted({ entry.oid for entry in entries if entry.kind == 'file' }
            - self._contents.keys())
        if not oids:
            return
        output = self.repo.git('cat-file', '--batch', stdin=''.join(f'{oid}\n' for oid in oids),
            output='bytes')
        # Each object is a line '<oid> <type> <size>' (or '<oid> missing'), its content, and a
        # new line
        position = 0
        while position < len(output):
            end = output.index(b'\n', position)
            header = output[position:end].decode(errors='replace').split()
            position = end + 1
            if len(header) == 3:
                size = int(header[2])
                self._contents[header[0]] = output[position:position + size]
                position += size + 1

    def extract(self, folder: str, target: str, max_file_size: int, max_size: int,
            skipped_extensions: tuple = ()) -> int:
        """ Write the regular files of the folder and its subfolders into the target folder of
        the disk, keeping their paths, e.g. for a program that reads them (asciidoctor): files of
        up to max_file_size bytes each, up to max_size bytes together, in up to
        MAX_EXTRACTED_FOLDERS folders, except the ones of the skipped extensions (lowercase,
        without dot, e.g. ('png', 'mp4')), which the program does not need. Symbolic links are
        not written, so the written files are only the ones of the commit. Return the bytes
        written. Raise GitError if git fails, or OSError if a file cannot be written """
        files = self._extracted_files(folder, max_file_size, max_size, skipped_extensions)
        self.prefetch([entry for _, entry in files])
        for path, entry in files:
            destination = os.path.join(target, *path.split('/'))
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            with open(destination, 'wb') as file:
                file.write(self.read(entry))
        return sum(entry.size for _, entry in files)

    def _extracted_files(self, folder: str, max_file_size: int, max_size: int,
            skipped_extensions: tuple) -> list:
        """ Return the files of the folder that extract() writes, as (path relative to the
        folder, TreeEntry) """
        files, folders, room, listed = [], [''], max_size, 0
        while folders and listed < MAX_EXTRACTED_FOLDERS:
            relative = folders.pop()
            listed += 1
            for name, entry in self.entries(join_path(folder, relative)).items():
                path = join_path(relative, name)
                if entry.kind == 'folder':
                    folders.append(path)
                elif '.' in name and name.rpartition('.')[2].lower() in skipped_extensions:
                    continue
                elif entry.kind == 'file' and entry.size <= min(max_file_size, room):
                    files.append((path, entry))
                    room -= entry.size
        return files

    def _list(self, folder: str) -> dict:
        """ Return the entries of the folder, listed by git (see entries()) """
        tree = self._tree(folder)
        if tree is None:
            return {}
        self._trees[folder] = tree[0]
        if tree[1] > MAX_TREE_SIZE:
            logger.warning('folder %s of commit %s of %s is too large to be listed', folder,
                self.commit, self.repo.path)
            return {}
        listing = self.repo.git('ls-tree', '-l', '-z', tree[0], output='bytes')
        return { name: entry for name, entry in listed_entries(listing) if is_name(name) }

    def _tree(self, folder: str) -> tuple | None:
        """ Return the object id and size of the tree of the folder, or None if it is not a
        folder """
        # <commit>:<path> takes the path as it is, not as a pattern, so names with * or : are
        # found. The path is a line of the input, so a new line would split it
        if '\n' in folder:
            return None
        # '<oid> <type> <size>', or '<path> missing'. The path may have spaces, so the line is
        # split from the end, and only an object id starts a valid line
        line = self.repo.git('cat-file', '--batch-check', stdin=f'{self.commit}:{folder}\n')
        parts = line.rsplit(' ', 2)
        if (len(parts) != 3 or not COMMIT_PATTERN.fullmatch(parts[0]) or parts[1] != 'tree'
                or not parts[2].isdigit()):
            return None
        return parts[0], int(parts[2])

def listed_entries(listing: bytes):
    """ Yield the path and the TreeEntry of each item of the listing of ls-tree -l -z: '<mode>
    <type> <oid> <size>\t<path>', ended by a null character, whose size is - for folders. Paths
    are the names in the tree of a folder, or the paths from the root with -r """
    for item in listing.split(b'\0'):
        fields, _, path = item.partition(b'\t')
        fields = fields.decode(errors='replace').split()
        if len(fields) == 4:
            mode, _, oid, size = fields
            kind = KINDS.get(mode, 'other')
            yield path.decode(errors='replace'), TreeEntry(kind,
                int(size) if kind in ('file', 'link') else 0, oid)

def is_name(name: str) -> bool:
    """ True if the text may be the name of a file of a folder: not empty, . nor .., and without
    slashes. git never makes others, but a crafted tree may have them """
    return name not in ('', '.', '..') and '/' not in name

def normal_path(path) -> str | None:
    """ Return the path relative to the root of the repo without . nor .. nor repeated or final
    slashes (e.g. intro/./sum/ is intro/sum), '' for the root, or None if it is not a text, it is
    absolute, it goes out of the repo, or it has a null or new line character """
    if not isinstance(path, str) or path.startswith('/') or '\0' in path or '\n' in path:
        return None
    path = posixpath.normpath(path) if path else '.'
    if path == '..' or path.startswith('../'):
        return None
    return '' if path == '.' else path

def join_path(folder: str, path: str) -> str:
    """ Return the path inside the folder, both normal paths (normal_path()) """
    return f'{folder}/{path}' if folder and path else folder or path

def is_inside(folder: str, path: str) -> bool:
    """ True if the normal path is the folder or is inside it """
    return not folder or path == folder or path.startswith(f'{folder}/')
