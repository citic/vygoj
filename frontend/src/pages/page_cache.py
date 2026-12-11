""" The pages of courses in AsciiDoc converted by asciidoctor, kept in the disk, so each version of
a page is converted once, not once per worker of gunicorn nor after each restart: asciidoctor
takes about 0.3 s for each process, mostly to start Ruby, and the course page loads every page
of its course to count their points. The pull job converts the pages of each new commit of a
professor repo in one process (page_conversion.py), and a worker that loads a page that is not
here converts it and keeps it (page_loader.py). The conversions of the pages of each professor
repo are next to its clone (CourseRepo.cache_folder()), named after their hash
(page_conversion_hash()):

    user/<username>/cache/<repo>/<hash>.html       # HTML of asciidoctor, not sanitized, with
                                                   # its banks of questions in JSON before it
    user/<username>/cache/<repo>/<hash>.rejected   # asciidoctor rejected the page: why, e.g.
                                                   # slow (ConversionError)

The hash depends on the tree of the folder of the file of the page in git, which changes when
any file inside it changes, so a change of a page, or of a file that it includes, converts again
only the pages of its folder, and sections that show the same files share their conversions. It
depends on the converter too (converter_hash()): a change of the extensions of VygOJ converts
every page again. The HTML is kept before it is sanitized, because the URLs that sanitize_html()
rewrites depend on the course. Files are written to a temporary file and renamed, so readers
never read half of one """

import contextlib
import hashlib
import logging
import os
import re
import tempfile
import time

from flask import current_app as app

import vyg
from content.document import INVALID, REJECTED_REASONS, converter_hash, read_html
from content.material_folder import MaterialFolder
from pages.question_reader import QUESTIONS_EXTENSION
from repos.disk_space import disk_low
from repos.professor_repo import CourseRepo

# Asciidoctor extensions of the pages, besides the ones of every file (ASCIIDOCTOR_EXTENSIONS):
# the one that takes their banks of questions out
PAGE_EXTENSIONS = (QUESTIONS_EXTENSION,)
# Extensions of the files of a conversion: its HTML, or a mark that asciidoctor rejected the page
HTML_EXTENSION = 'html'
REJECTED_EXTENSION = 'rejected'
# Names of the files of conversions: their hash and their extension
FILE_PATTERN = re.compile(r'([0-9a-f]{64})\.(html|rejected)')
# Prefix of the temporary files, and seconds after which one was left by a process that stopped
# while it wrote it, so the cleanup removes it
TEMPORARY_PREFIX = '.tmp-'
TEMPORARY_AGE = 3600

logger = logging.getLogger(__name__)

def page_conversion_hash(folder: MaterialFolder, name: str) -> str | None:
    """ Return the hash of the conversion of the AsciiDoc file of the given name of the folder of
    a page: of the tree of the folder in git, the name, the limits of the files that asciidoctor
    reads (MAX_STATEMENT_SIZE and MAX_PROBLEM_SIZE), and the converter, or None if the folder does
    not exist. Raise GitError if git fails """
    tree = folder.tree.folder_id(folder.path)
    if tree is None:
        return None
    parts = (tree, name, str(app.config['MAX_STATEMENT_SIZE']),
        str(app.config['MAX_PROBLEM_SIZE']), converter_hash(PAGE_EXTENSIONS))
    return hashlib.sha256('\0'.join(parts).encode(errors='surrogatepass')).hexdigest()

class PageCache:
    """ The conversions of the pages of the courses of a professor repo """

    def __init__(self, folder: str):
        """ Use the conversions of the given folder (CourseRepo.cache_folder()) """
        self.folder = folder

    @staticmethod
    def of(course: vyg.Course) -> 'PageCache':
        """ Return the conversions of the pages of the repo of the course """
        return PageCache(CourseRepo(course.folder).cache_folder())

    def path(self, conversion_hash: str, extension: str) -> str:
        """ Return the path of the file of the conversion of the given hash and extension """
        return os.path.join(self.folder, f'{conversion_hash}.{extension}')

    def read(self, conversion_hash: str) -> str | None:
        """ Return the HTML of the conversion, or None if the cache does not have it """
        try:
            return read_html(self.path(conversion_hash, HTML_EXTENSION),
                app.config['MAX_PROBLEM_SIZE'])
        except FileNotFoundError:
            return None
        except OSError:
            logger.exception('could not read the conversion %s of %s', conversion_hash,
                self.folder)
            return None

    def rejected(self, conversion_hash: str) -> str | None:
        """ Return why asciidoctor rejected the page of the conversion (REJECTED_REASONS), or None
        if the cache does not know that it rejected it """
        try:
            with open(self.path(conversion_hash, REJECTED_EXTENSION), 'rb') as file:
                reason = file.read(16).decode(errors='replace')
        except FileNotFoundError:
            return None
        except OSError:
            logger.exception('could not read the conversion %s of %s', conversion_hash,
                self.folder)
            return None
        return reason if reason in REJECTED_REASONS else INVALID

    def has(self, conversion_hash: str) -> bool:
        """ True if the cache has the HTML of the conversion, or knows that it was rejected """
        return any(os.path.isfile(self.path(conversion_hash, extension))
            for extension in (HTML_EXTENSION, REJECTED_EXTENSION))

    def store(self, conversion_hash: str, html: str):
        """ Keep the HTML of the conversion (write()) """
        self.write(conversion_hash, HTML_EXTENSION, html)

    def reject(self, conversion_hash: str, reason: str):
        """ Keep that asciidoctor rejected the page of the conversion, and why (REJECTED_REASONS),
        so it is not converted again (write()) """
        self.write(conversion_hash, REJECTED_EXTENSION, reason)

    def write(self, conversion_hash: str, extension: str, content: str):
        """ Keep the file of the conversion with the given extension and content, unless the disk
        of DATA_FOLDER is low (disk_low()). Two processes that keep the same conversion leave one
        of them. Errors go to the log: the page is converted again when it is used """
        if disk_low():
            return
        temporary = None
        try:
            os.makedirs(self.folder, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.folder, prefix=TEMPORARY_PREFIX,
                    delete=False) as file:
                temporary = file.name
                file.write(content.encode())
            os.replace(temporary, self.path(conversion_hash, extension))
        except OSError:
            logger.exception('could not keep the conversion %s in %s', conversion_hash,
                self.folder)
            if temporary:
                with contextlib.suppress(OSError):
                    os.remove(temporary)

    def clean(self, used: set):
        """ Remove the conversions whose hashes are not in the used ones, and the temporary files
        left by processes that stopped while they wrote them. Errors go to the log """
        try:
            names = os.listdir(self.folder)
        except FileNotFoundError:
            return
        oldest = time.time() - TEMPORARY_AGE
        for name in names:
            match = FILE_PATTERN.fullmatch(name)
            path = os.path.join(self.folder, name)
            try:
                if ((match and match[1] not in used) or (name.startswith(TEMPORARY_PREFIX)
                        and os.path.getmtime(path) < oldest)):
                    os.remove(path)
            except FileNotFoundError:
                # Another process removed or renamed it
                continue
            except OSError:
                logger.exception('could not remove %s', path)
