""" The pages of courses converted by asciidoctor and kept in the disk (src/pages/page_cache.py):
the hash of each conversion, the pages that workers convert and read, the ones that asciidoctor
rejects, and why, e.g. they take too long or too much memory, and the conversion of the pages of
each pull in one process, with the cleanup of the conversions that no version in use needs
(src/pages/page_conversion.py) """
import os
import shutil
import subprocess
import sys
import time

import pytest

import conftest
import support
from test_course_pages import commit_pages
from content import document
from content.material_cache import MaterialCache
from content.material_folder import MaterialFolder
from courses.repo_course import parse_courses
from db import db
from pages import page_cache, page_conversion
from pages.page_cache import TEMPORARY_AGE, page_conversion_hash
from pages.page_conversion import prepare_pages
from repos.git_tree import GitTree
from repos.professor_repo import ProfessorRepo

app = conftest.app
needs_asciidoctor = pytest.mark.skipif(not shutil.which('asciidoctor'),
    reason='asciidoctor is not installed')

# Pages of the lessons of the sample course, besides cursors: one more in its folder, one that
# asciidoctor rejects (it is not UTF-8), one in another folder, and one in Markdown, which is not
# converted by asciidoctor
PAGES = [{ 'type': 'page', 'file': '_lessons/first.adoc' },
    { 'type': 'page', 'file': '_lessons/broken.adoc' },
    { 'type': 'page', 'file': 'extra/other.adoc' },
    { 'type': 'page', 'file': '_lessons/notes.md' }]
FILES = { 'intro/_lessons/first.adoc': '= First\n\nThe first lesson.\n',
    'intro/_lessons/broken.adoc': b'= Broken\n\n\xff\xfe\n',
    'intro/extra/other.adoc': '= Other\n\nAnother folder.\n',
    'intro/_lessons/notes.md': '# Notes\n\nIn Markdown.\n' }

@pytest.fixture(name='teaching')
def fixture_teaching(client, professor, course_repo):
    """ The professor of the sample course, logged in """
    assert course_repo
    client.login(professor)
    return client

@pytest.fixture(name='processes')
def fixture_processes(monkeypatch) -> list:
    """ Return the commands of asciidoctor that the test runs, which run as they are """
    commands = []
    def run_bounded(command, *args):
        commands.append(command)
        return original(command, *args)
    original = document.run_bounded
    monkeypatch.setattr(document, 'run_bounded', run_bounded)
    return commands

def no_asciidoctor(*_args):
    """ Fail the test, in the place of asciidoctor, which must not run """
    pytest.fail('asciidoctor ran')

def cache_files(data_folder) -> list:
    """ Return the names of the files of the converted pages of the sample repo, sorted """
    folder = data_folder / 'user' / 'prof' / 'cache' / 'courses'
    return sorted(os.listdir(folder)) if folder.exists() else []

def extensions(names: list) -> list:
    """ Return the extensions of the given names of files, sorted """
    return sorted(name.rpartition('.')[2] for name in names)

def rejections(data_folder) -> list:
    """ Return why asciidoctor rejected the pages of the sample repo that it rejected, sorted """
    folder = data_folder / 'user' / 'prof' / 'cache' / 'courses'
    return sorted((folder / name).read_text() for name in cache_files(data_folder)
        if name.endswith('.rejected'))

def prepare(course_repo, deadline: float = None) -> int:
    """ Convert the pages of the last commit of the sample repo, as a pull job does after the
    pull. Return the number of pages converted """
    with app.app_context():
        clone = db.session.get(ProfessorRepo, course_repo.repo_id).clone()
        head = clone.head()
        courses, _ = parse_courses(clone.read_catalog(head)[0], clone.path)
        return prepare_pages(clone, head, list(courses.values()),
            time.monotonic() + 60 if deadline is None else deadline)

def test_hash_of_conversions(course_repo, monkeypatch):
    """ The hash of the conversion of a page changes with the files of its folder, its name, the
    limits of the files that asciidoctor reads, and the converter, and not with other folders """
    first = course_repo.head()
    other_folder = course_repo.commit({ 'intro/sum/problem.md': '# Sum\n\nAnother text.\n' })
    included = course_repo.commit({ 'intro/_lessons/read.c': 'int main(void) { }\n' })
    with app.app_context():
        def conversion_hash(commit: str, folder: str = 'intro/_lessons',
                name: str = 'cursors.adoc') -> str | None:
            return page_conversion_hash(MaterialFolder(None, GitTree(course_repo.path, commit),
                folder), name)
        original = conversion_hash(first)
        assert len(original) == 64 and original == conversion_hash(other_folder)
        assert original not in (conversion_hash(included), conversion_hash(first, name='x.adoc'))
        assert conversion_hash(first, '') and conversion_hash(first, 'intro/nothing') is None
        monkeypatch.setitem(app.config, 'MAX_PROBLEM_SIZE', app.config['MAX_PROBLEM_SIZE'] + 1)
        bigger = conversion_hash(first)
        monkeypatch.setattr(page_cache, 'converter_hash', lambda extensions: 'new')
        assert len({original, bigger, conversion_hash(first)}) == 3

@needs_asciidoctor
def test_pages_are_converted_once(teaching, course_repo, data_folder, monkeypatch):
    """ A worker that loads a page in AsciiDoc keeps its conversion in the disk, so the next ones,
    or the same one after a restart, read it without asciidoctor, also in a version of the course
    that changed other folders. A change of a file that it includes converts it again """
    assert 'A file has a cursor of reading.' in teaching.get('/page/CI0112/cursors').text
    files = cache_files(data_folder)
    assert extensions(files) == ['html']
    MaterialCache.clear()
    with monkeypatch.context() as patch:
        patch.setattr(document, 'run_bounded', no_asciidoctor)
        page = teaching.get('/page/CI0112/cursors').text
        assert 'A file has a cursor of reading.' in page and 'return getchar()' in page
        course_repo.commit({ 'intro/sum/problem.md': '# Sum\n\nAnother text.\n' })
        assert 'A file has a cursor of reading.' in teaching.get('/page/CI0112/cursors').text
    course_repo.commit({ 'intro/_lessons/read.c': 'int main(void) { return 1; }\n' })
    assert 'return 1;' in teaching.get('/page/CI0112/cursors').text
    assert len(cache_files(data_folder)) == 2 and files[0] in cache_files(data_folder)

@needs_asciidoctor
def test_rejected_pages(teaching, course_repo, data_folder, monkeypatch):
    """ A page that asciidoctor rejects, e.g. it is not UTF-8 or it takes too long, is not
    converted again until its folder changes, and shows the same warning to its professor, which
    tells why. A failure that may not repeat, e.g. asciidoctor is not installed, is not kept """
    course_repo.commit({ 'intro/_lessons/cursors.adoc': b'= Cursors\n\n\xff\xfe\n' })
    invalid = 'cursors.adoc could not be converted to HTML'
    slow = 'cursors.adoc was not converted to HTML, so it is empty: asciidoctor takes more than'
    assert invalid in teaching.get('/page/CI0112/cursors').text
    assert rejections(data_folder) == ['invalid']
    MaterialCache.clear()
    with monkeypatch.context() as patch:
        patch.setattr(document, 'run_bounded', no_asciidoctor)
        assert invalid in teaching.get('/page/CI0112/cursors').text
        patch.setattr(document, 'run_bounded',
            support.stop_asciidoctor(subprocess.TimeoutExpired('asciidoctor', 30)))
        course_repo.commit({ 'intro/_lessons/cursors.adoc': '= Cursors\n\nSlow.\n' })
        assert slow in teaching.get('/page/CI0112/cursors').text
        MaterialCache.clear()
        patch.setattr(document, 'run_bounded', no_asciidoctor)
        assert slow in teaching.get('/page/CI0112/cursors').text
        assert rejections(data_folder) == ['invalid', 'slow']
        patch.setattr(document, 'run_bounded',
            support.stop_asciidoctor(FileNotFoundError('asciidoctor')))
        course_repo.commit({ 'intro/_lessons/cursors.adoc': '= Cursors\n\nInstalled.\n' })
        assert invalid in teaching.get('/page/CI0112/cursors').text
        assert rejections(data_folder) == ['invalid', 'slow']
    MaterialCache.clear()
    assert 'Installed.' in teaching.get('/page/CI0112/cursors').text
    assert extensions(cache_files(data_folder)) == ['html', 'rejected', 'rejected']

@pytest.mark.skipif(sys.platform != 'linux' or not shutil.which('asciidoctor'),
    reason='only Linux limits the memory of asciidoctor')
def test_pages_that_take_too_much_memory(teaching, course_repo, data_folder):
    """ A page whose attributes repeat a text exponentially, which would take gigabytes of memory,
    is rejected at once, with a warning for its professor (ASCIIDOCTOR_MAX_MEMORY) """
    attributes = ''.join(f':a{i}: {{a{i - 1}}}{{a{i - 1}}}\n' for i in range(1, 28))
    course_repo.commit({ 'intro/_lessons/cursors.adoc':
        f'= Cursors\n:a0: xxxxxxxxxxxxxxxx\n{attributes}\n{{a27}}\n' })
    started = time.monotonic()
    page = teaching.get('/page/CI0112/cursors').text
    assert 'asciidoctor needs more than 1073741824 bytes of memory' in page
    assert time.monotonic() - started < document.ASCIIDOCTOR_TIMEOUT / 2
    assert rejections(data_folder) == ['memory']

@needs_asciidoctor
def test_conversion_of_a_pull(teaching, course_repo, data_folder, monkeypatch, processes):
    """ The pages in AsciiDoc of a new commit are converted in one process of asciidoctor, which
    goes on with the pages after one that it rejects, and workers read them as they are. A
    second time there is nothing to convert. Pages in Markdown are not converted """
    commit_pages(course_repo, PAGES, FILES)
    assert prepare(course_repo) == 3
    # The process stopped at the rejected page, and another one converted the rest
    assert len(processes) == 2
    assert extensions(cache_files(data_folder)) == ['html', 'html', 'html', 'rejected']
    with monkeypatch.context() as patch:
        patch.setattr(document, 'run_bounded', no_asciidoctor)
        for name, text in [('first', 'The first lesson.'), ('other', 'Another folder.'),
                ('cursors', 'return getchar()'), ('notes', 'In Markdown.')]:
            page = teaching.get(f'/page/CI0112/{name}')
            assert page.status_code == 200 and text in page.text, name
        assert 'broken.adoc could not be converted' in teaching.get('/page/CI0112/broken').text
    del processes[:]
    assert prepare(course_repo) == 0 and not processes

@needs_asciidoctor
def test_batches_of_a_pull(course_repo, data_folder, monkeypatch, processes):
    """ The folders of the pages are written for asciidoctor in batches of up to about
    MAX_PROBLEM_SIZE bytes, with a process each one. Pages that are not converted before the time
    of the job ends are left for the workers """
    commit_pages(course_repo, PAGES[:1] + PAGES[2:3], FILES)
    assert prepare(course_repo, time.monotonic() - 1) == 0
    assert not processes and not cache_files(data_folder)
    original = page_conversion.write_folder
    monkeypatch.setattr(page_conversion, 'write_folder',
        lambda *args: original(*args) + app.config['MAX_PROBLEM_SIZE'])
    assert prepare(course_repo) == 3 and len(processes) == 2

@needs_asciidoctor
def test_slow_pages_of_a_pull(course_repo, data_folder, monkeypatch, processes):
    """ Each process of asciidoctor of a pull gets ASCIIDOCTOR_TIMEOUT seconds, so a page is
    rejected as too slow only when it takes them as the first one of its process. A process that
    was stopped after it converted some pages keeps them but the last one, which may be half
    written, and another process goes on with the rest. The end of the time of the job rejects
    no page """
    commit_pages(course_repo, PAGES[:1] + PAGES[2:3], FILES)
    spy = document.run_bounded
    def stop(command, env, _timeout, max_output, cwd):
        # The first process converts two of the three pages, and then its time ends while it
        # converts the third one, as the time of the next process
        if not processes:
            files = command.index('-D') + 2
            spy(command[:files + 2], env, 60, max_output, cwd)
        else:
            processes.append(command)
        raise subprocess.TimeoutExpired(command, document.ASCIIDOCTOR_TIMEOUT)
    with monkeypatch.context() as patch:
        patch.setattr(document, 'run_bounded', support.stop_asciidoctor(
            subprocess.TimeoutExpired('asciidoctor', document.ASCIIDOCTOR_TIMEOUT / 2)))
        assert prepare(course_repo, time.monotonic() + document.ASCIIDOCTOR_TIMEOUT / 2) == 0
        assert not cache_files(data_folder)
        patch.setattr(document, 'run_bounded', stop)
        assert prepare(course_repo) == 1 and len(processes) == 2
        assert extensions(cache_files(data_folder)) == ['html', 'rejected']
        assert rejections(data_folder) == ['slow']
    # The page that may be half written is converted the next time
    del processes[:]
    assert prepare(course_repo) == 1 and len(processes) == 1
    assert extensions(cache_files(data_folder)) == ['html', 'html', 'rejected']

@needs_asciidoctor
def test_cleanup_of_a_pull(course_repo, data_folder):
    """ A pull removes the conversions that neither its commit nor the ones of the sections use,
    and the temporary files left long ago by processes that stopped while they wrote them """
    commit_pages(course_repo, PAGES[:1] + PAGES[2:3], FILES)
    assert prepare(course_repo) == 3
    first = set(cache_files(data_folder))
    support.add_section(app)
    course_repo.commit({ 'intro/_lessons/first.adoc': '= First\n\nChanged.\n' })
    # The lessons of the folder that changed are converted again, and the other folder is not
    assert prepare(course_repo) == 2
    second = set(cache_files(data_folder))
    assert len(second) == 5 and first < second
    with app.app_context():
        clone = db.session.get(ProfessorRepo, course_repo.repo_id).clone()
        for commit in clone.section_commits():
            clone.release_commit(commit)
    folder = data_folder / 'user' / 'prof' / 'cache' / 'courses'
    (folder / '.tmp-old').write_text('cut')
    os.utime(folder / '.tmp-old', (0, time.time() - TEMPORARY_AGE - 1))
    (folder / '.tmp-new').write_text('being written')
    course_repo.commit({ 'intro/sum/problem.md': '# Sum\n\nAnother text.\n' })
    assert prepare(course_repo) == 0
    # The two lessons of the first commit are gone, and the page of the other folder stays
    remaining = set(cache_files(data_folder))
    assert '.tmp-new' in remaining and '.tmp-old' not in remaining
    remaining.remove('.tmp-new')
    assert len(remaining) == 3 and second - first < remaining and len(remaining & first) == 1
