""" Git repos and the files of their commits, without database: the commands that GitRepo runs
(pack(), bounded_git()), and GitTree, which lists the folders of a commit, one by one or many at
once, and reads its files, with the bounds of untrusted repos, and normal paths. See "Professor
repositories and courses" in design/readme.adoc """
import hashlib
import os
import subprocess
import sys

import pytest

import support
from repos import git_repo, git_tree
from repos.git_repo import GitError, GitRepo, run_bounded
from repos.git_tree import GitTree, normal_path

# Git repos ----------------------------------------------------------------------------------------

def blob_texts(prefix: str, count: int) -> list:
    """ Return texts whose blobs of git have ids that start with the prefix, the name of their
    folder of loose objects """
    texts, number = [], 0
    while len(texts) < count:
        data = f'version {number}\n'.encode()
        if hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest().startswith(prefix):
            texts.append(data.decode())
        number += 1
    return texts

def loose_objects(repo: GitRepo) -> int:
    """ Return the number of loose objects of the repo """
    counts = dict(line.split(': ') for line in repo.git('count-objects', '-v').splitlines())
    return int(counts['count'])

def test_pack_loose_objects(tmp_path):
    """ git packs the loose objects of a repo when they are more than the given number, which it
    estimates from their folder 17 (more than number / 256 there), and leaves them loose before """
    repo = GitRepo(str(tmp_path / 'repo'))
    repo.create()
    for number, text in enumerate(blob_texts('17', 2)):
        repo.commit_files('refs/heads/main', { f'file{number}.txt': text }, [], 'Add a file')
    repo.pack(6700)
    assert loose_objects(repo) > 0
    repo.pack(1)
    assert loose_objects(repo) == 0
    assert repo.read_file(repo.last_commit('refs/heads/main'), 'file1.txt').startswith('version')

def test_bounded_git_output(tmp_path, monkeypatch):
    """ A bounded git command returns its output as bytes, or None beyond the given bytes, and
    fails as git() does """
    repo = GitRepo(str(tmp_path / 'repo'))
    support.commit_files(repo.path, { f'file{number}.txt': 'text' for number in range(20) })
    listing = repo.git('ls-tree', '-r', 'HEAD', output='bytes')
    assert repo.bounded_git('ls-tree', '-r', 'HEAD', max_output=len(listing)) == listing
    assert repo.bounded_git('ls-tree', '-r', 'HEAD', max_output=len(listing) - 1) is None
    with pytest.raises(GitError) as error:
        repo.bounded_git('cat-file', '-t', '0' * 40, max_output=1000)
    assert not error.value.timed_out and error.value.stderr
    monkeypatch.setattr(git_repo, 'GIT_TIMEOUT', 0)
    with pytest.raises(GitError) as error:
        repo.bounded_git('ls-tree', '-r', 'HEAD', max_output=len(listing))
    assert error.value.timed_out

def test_run_bounded_reads_both_outputs():
    """ A command that fills its error output before it writes its output never blocks, and
    either output beyond the bound stops it """
    script = 'import sys; sys.stderr.write("e" * 1000000); sys.stderr.flush(); print("done")'
    completed = run_bounded([sys.executable, '-c', script], dict(os.environ), 10, 2000000)
    assert completed.returncode == 0 and completed.stdout.strip() == b'done'
    assert len(completed.stderr) == 1000000
    assert run_bounded([sys.executable, '-c', script], dict(os.environ), 10, 100000) is None
    with pytest.raises(subprocess.TimeoutExpired):
        run_bounded([sys.executable, '-c', 'import time; time.sleep(10)'], dict(os.environ), 0.2,
            1000)

# Files of commits ---------------------------------------------------------------------------------

def test_git_tree_lists_and_reads_files(tmp_path):
    """ A tree lists the folders of a commit with the kind and size of each entry, finds names
    with spaces and characters of patterns, reads files one by one or many at once, and never
    follows symbolic links """
    repo = str(tmp_path / 'repo')
    commit = support.commit_files(repo, { 'a b/c:d/x*.txt': 'hi\n', 'big.bin': b'\0' * 1000,
        'f.txt': 'f\n' }, links={ 'link': '/etc/passwd' })
    with pytest.raises(ValueError):
        GitTree(repo, 'main')
    tree = GitTree(repo, commit)
    root = tree.entries('')
    assert list(root) == ['a b', 'big.bin', 'f.txt', 'link']
    assert [entry.kind for entry in root.values()] == ['folder', 'file', 'file', 'link']
    assert root['big.bin'].size == 1000 and root['link'].size == len('/etc/passwd')
    entry = tree.entry('a b/c:d/x*.txt')
    assert entry.kind == 'file' and tree.read(entry) == b'hi\n'
    assert tree.entries('missing') == tree.entries('f.txt') == tree.entries('link') == {}
    assert tree.entry('a b/missing') is None and tree.entry('a b/c:d/x?.txt') is None
    tree.prefetch([root['f.txt'], root['big.bin'], root['link']])
    # The files read at once need no git, but links are never read with them
    tree.repo = GitRepo(str(tmp_path / 'gone'))
    assert tree.read(root['f.txt']) == b'f\n' and tree.read(root['big.bin']) == b'\0' * 1000
    with pytest.raises(GitError):
        tree.read(root['link'])

def test_git_tree_bounds_folders(tmp_path, monkeypatch):
    """ A folder whose tree is larger than MAX_TREE_SIZE is not listed, and names that a crafted
    tree may have, such as .., are skipped """
    repo = str(tmp_path / 'repo')
    commit = support.commit_files(repo, { f'many/{number}.txt': '' for number in range(100) })
    monkeypatch.setattr(git_tree, 'MAX_TREE_SIZE', 1000)
    tree = GitTree(repo, commit)
    assert tree.entries('many') == {} and list(tree.entries('')) == ['many']
    blob = support.git(repo, 'hash-object', '-w', '--stdin', stdin='secret\n')
    crafted = support.git(repo, 'mktree', stdin=f'100644 blob {blob}\t..\n'
        f'100644 blob {blob}\tok.txt\n')
    commit = support.git(repo, 'commit-tree', crafted, '-m', 'Crafted')
    assert list(GitTree(repo, commit).entries('')) == ['ok.txt']

TREE_FILES = { 'p/vygoj.json': '{}', 'p/tests/input001.txt': '1\n', 'p/sub/deep/z.txt': 'z',
    'a b/x*/f.txt': 'f', 'a b/other.txt': 'o', 'f.txt': 'f' }

def test_git_tree_lists_trees_at_once(tmp_path):
    """ The folders listed at once, and every folder inside them, have the entries that each one
    has listed on its own, and need no more git, also for missing folders. The folders of their
    paths are not listed by halves """
    repo = str(tmp_path / 'repo')
    commit = support.commit_files(repo, TREE_FILES, links={ 'p/link': 'tests' })
    tree = GitTree(repo, commit)
    tree.list_trees(['p', 'a b/x*', 'missing', 'f.txt', 'p/link', ''])
    alone = GitTree(repo, commit)
    folders = ['p', 'p/tests', 'p/sub', 'p/sub/deep', 'a b/x*', 'missing', 'f.txt', 'p/link',
        'p/missing', 'p/link/input001.txt']
    expected = { folder: list(alone.entries(folder).items()) for folder in folders }
    tree.repo = GitRepo(str(tmp_path / 'gone'))
    assert { folder: list(tree.entries(folder).items()) for folder in folders } == expected
    assert list(tree.entries('p')) == ['link', 'sub', 'tests', 'vygoj.json']
    for folder in ('a b', ''):
        with pytest.raises(GitError):
            tree.entries(folder)

@pytest.mark.parametrize('bound, value', [('MAX_LISTING_SIZE', 100),
    ('MAX_LISTED_PATHS_SIZE', 5)])
def test_git_tree_bounds_listings(tmp_path, monkeypatch, bound, value):
    """ Folders whose listing or paths are too large are not listed at once, and each one is
    listed on its own when it is needed """
    repo = str(tmp_path / 'repo')
    tree = GitTree(repo, support.commit_files(repo, TREE_FILES))
    monkeypatch.setattr(git_tree, bound, value)
    tree.list_trees(['p', 'a b/x*'])
    assert list(tree.entries('p/tests')) == ['input001.txt']
    tree.repo = GitRepo(str(tmp_path / 'gone'))
    with pytest.raises(GitError):
        tree.entries('p')

def test_git_tree_bounds_trees_listed_at_once(tmp_path, monkeypatch):
    """ A folder listed at once whose tree is larger than MAX_TREE_SIZE has no entries, as on
    its own, and the folders inside it keep theirs """
    repo = str(tmp_path / 'repo')
    commit = support.commit_files(repo, { **{ f'many/{number}.txt': '' for number in range(100) },
        'many/sub/a.txt': 'a' })
    monkeypatch.setattr(git_tree, 'MAX_TREE_SIZE', 1000)
    tree = GitTree(repo, commit)
    tree.list_trees(['many'])
    assert tree.entries('many') == GitTree(repo, commit).entries('many') == {}
    assert list(tree.entries('many/sub')) == ['a.txt']

def test_git_tree_extracts_regular_files(tmp_path):
    """ The files of a folder are written to the disk with their paths, bounded, without
    symbolic links """
    repo = str(tmp_path / 'repo')
    commit = support.commit_files(repo, { 'p/a.adoc': 'a', 'p/tests/input000.txt': '1 2\n',
        'p/big.txt': 'x' * 100, 'p/sub/deep/z.txt': 'z', 'other.txt': 'o' },
        links={ 'p/link.txt': '/etc/passwd' })
    target = tmp_path / 'target'
    GitTree(repo, commit).extract('p', str(target), 50, 1000)
    assert sorted(str(path.relative_to(target)) for path in target.rglob('*')
        if not path.is_dir()) == ['a.adoc', 'sub/deep/z.txt', 'tests/input000.txt']

@pytest.mark.parametrize('path, expected', [('', ''), ('.', ''), ('a/./b/', 'a/b'),
    ('a//b', 'a/b'), ('a/../b', 'b'), ('a b/c:d', 'a b/c:d'), ('..', None), ('a/../..', None),
    ('../a', None), ('/etc', None), ('a\0b', None), ('a\nb', None), (None, None), (42, None)])
def test_normal_path(path, expected):
    """ Paths of repos are relative to their root, without . nor .., and never go out of it """
    assert normal_path(path) == expected
