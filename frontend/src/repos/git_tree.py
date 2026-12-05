""" The files of a commit of a git repo, read from its objects, without a working tree. The clones
of professor repos are bare (professor_repo.py), and each version of a course is a commit of its
clone: the last pull (main) or the commit of a section. GitTree lists the folders of a commit and
reads its files, so the loaders of courses and problems (config_file.py,
problems/problem_loader.py) and the routes of their images and videos need no files on the disk.

Paths are relative to the root of the repo, with / between their parts (e.g. intro/sum/vygoj.json),
and '' is the root. They come from configuration files written by professors and from URLs, so
normal_path() normalizes them and refuses the ones that go out of the repo. Each entry of a folder
has the mode that git keeps: only regular files are read, and symbolic links (whose content is the
path where they point) and submodules are never followed. Repos are untrusted, so a folder whose
tree is larger than MAX_TREE_SIZE is not listed, names that are not names of files (., .., or with
a slash, which a crafted tree may have) are skipped, and callers check the size of each file in its
entry before reading it """

import dataclasses
import logging
import os
import posixpath

from repos.git_repo import COMMIT_PATTERN, GitRepo

# Bytes of the tree of a folder that is listed, about 20000 entries with names of 20 characters,
# far more than the files of a problem (MAX_PROBLEM_TESTS, MAX_INITIAL_ENTRIES)
MAX_TREE_SIZE = 1024 * 1024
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
        # Files read in advance, as {object id: content}
        self._contents = {}

    def entries(self, folder: str) -> dict:
        """ Return the entries of the folder, as {name: TreeEntry} sorted by name, or an empty
        dictionary if it does not exist, it is not a folder, or its tree is larger than
        MAX_TREE_SIZE. Raise GitError if git fails """
        if folder not in self._folders:
            self._folders[folder] = self._list(folder)
        return self._folders[folder]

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

    def extract(self, folder: str, target: str, max_file_size: int, max_size: int):
        """ Write the regular files of the folder and its subfolders into the target folder of
        the disk, keeping their paths, e.g. for a program that reads them (asciidoctor): files of
        up to max_file_size bytes each, up to max_size bytes together, in up to
        MAX_EXTRACTED_FOLDERS folders. Symbolic links are not written, so the written files are
        only the ones of the commit. Raise GitError if git fails, or OSError if a file cannot be
        written """
        files, folders, room, listed = [], [''], max_size, 0
        while folders and listed < MAX_EXTRACTED_FOLDERS:
            relative = folders.pop()
            listed += 1
            for name, entry in self.entries(join_path(folder, relative)).items():
                path = join_path(relative, name)
                if entry.kind == 'folder':
                    folders.append(path)
                elif entry.kind == 'file' and entry.size <= min(max_file_size, room):
                    files.append((path, entry))
                    room -= entry.size
        self.prefetch([entry for _, entry in files])
        for path, entry in files:
            destination = os.path.join(target, *path.split('/'))
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            with open(destination, 'wb') as file:
                file.write(self.read(entry))

    def _list(self, folder: str) -> dict:
        """ Return the entries of the folder, listed by git (see entries()) """
        # <commit>:<path> takes the path as it is, not as a pattern, so names with * or : are
        # found. The path is a line of the input, so a new line would split it
        if '\n' in folder:
            return {}
        # '<oid> <type> <size>', or '<path> missing'. The path may have spaces, so the line is
        # split from the end, and only an object id starts a valid line
        line = self.repo.git('cat-file', '--batch-check', stdin=f'{self.commit}:{folder}\n')
        parts = line.rsplit(' ', 2)
        if (len(parts) != 3 or not COMMIT_PATTERN.fullmatch(parts[0]) or parts[1] != 'tree'
                or not parts[2].isdigit()):
            return {}
        if int(parts[2]) > MAX_TREE_SIZE:
            logger.warning('folder %s of commit %s of %s is too large to be listed', folder,
                self.commit, self.repo.path)
            return {}
        # Each entry is '<mode> <type> <oid> <size>\t<name>', ended by a null character. The size
        # is - for folders
        entries = {}
        for item in self.repo.git('ls-tree', '-l', '-z', parts[0], output='bytes').split(b'\0'):
            fields, _, name = item.partition(b'\t')
            fields = fields.decode(errors='replace').split()
            name = name.decode(errors='replace')
            if len(fields) == 4 and is_name(name):
                mode, _, oid, size = fields
                kind = KINDS.get(mode, 'other')
                entries[name] = TreeEntry(kind, int(size) if kind in ('file', 'link') else 0, oid)
        return entries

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
