""" Loads the pages of courses: the file of each one, converted to HTML, in the version of its
course, a commit of its professor repo read from the objects of its clone (repos/git_tree.py) """
import posixpath
import sys
import urllib.parse

from flask import current_app as app

import vyg
from content.document import FORMATS, convert_file, renumber_headings, take_title
from content.material_cache import MaterialCache
from content.material_folder import MaterialFolder, course_tree, material_path
from repos.git_tree import normal_path
from repos.student_repo import NAME_PATTERN
from sanitize import sanitize_html


def file_path(page: vyg.Page) -> str | None:
    """ Return the path of the file of the page relative to the root of the repo of its course,
    from the folder of the material that contains it (e.g. intro/_lessons/files.adoc for the
    file _lessons/files.adoc of the section intro), or None if it has no file or its file goes out
    of the repo. The file comes from the configuration file of the repo, written by its professor,
    so a file such as ../../x.adoc or /etc/passwd never leaves the repo """
    folder = material_path(page)
    if folder is None or not page.file:
        return None
    path = normal_path(posixpath.join(folder, page.file))
    # The last part must name a file: . or .. or a final slash name a folder, whose parent would be
    # the folder of the files of the page
    if not path or posixpath.basename(path) != posixpath.basename(page.file):
        return None
    return path

def memory_size(page: vyg.Page) -> int:
    """ Return the bytes of memory of a loaded page, almost all of them its content """
    return sys.getsizeof(page.content) + sys.getsizeof(page.content_title)

class PageLoader:
    """ Fills a vyg.Page with the HTML of its file in the version of its course """

    @staticmethod
    def load(page: vyg.Page) -> vyg.Page:
        """ Return a copy of the page of a course with its file loaded, from the cache of this
        worker (MaterialCache), or else from its file. The page of the course is not changed, and
        the copy must not be changed: other threads may be using it. Raise GitError if git
        fails """
        return MaterialCache.load(page, PageLoader.load_file, memory_size)

    @staticmethod
    def load_file(page: vyg.Page):
        """ Load the content of the page from its file, sanitized, with its first heading as its
        title. A file that cannot be loaded leaves the page empty, with a warning for the
        professor. Only load() calls it, on a copy that no other thread sees until it is loaded """
        path = file_path(page)
        if path is None:
            page.add_warning('page_out_of_repo' if page.file else 'no_page_file',
                {'file': page.file})
            content = ''
        else:
            content = PageLoader.convert(page, *posixpath.split(path))
        # Answers and grades will keep pages by name, as runs keep problems
        if not NAME_PATTERN.fullmatch(page.name):
            page.add_warning('invalid_page_name', {'name': page.name})
        page.content_title, content = take_title(sanitize_html(content,
            f'{PageLoader.page_url(page)}/files/'))
        page.content = renumber_headings(content)
        page.file_loaded = True

    @staticmethod
    def convert(page: vyg.Page, folder_path: str, name: str) -> str:
        """ Return the HTML of the file of the given name of the folder of the page (a normal path
        in the repo of its course), not sanitized, or an empty text with a warning for the
        professor if its format is not one of FORMATS, it does not exist, it cannot be loaded, or
        asciidoctor cannot convert it. The files of its folder are its images, videos, and the
        files that it includes. Raise GitError if git fails """
        if posixpath.splitext(name)[1][1:] not in FORMATS:
            page.add_warning('unknown_page_format', {'file': page.file})
            return ''
        folder = MaterialFolder(page, course_tree(page.get_course()), folder_path)
        entry = folder.entry(name)
        if entry is None or entry.kind not in ('file', 'link'):
            page.add_warning('missing_page_file', {'file': page.file})
            return ''
        max_size = app.config['MAX_STATEMENT_SIZE']
        # A larger file or a symbolic link gets its own warning
        if not folder.loadable(name, max_size):
            return ''
        content = convert_file(folder, name, max_size, app.config['MAX_PROBLEM_SIZE'])
        if content is None:
            page.add_warning('page_failed', {'file': page.file})
        return content or ''

    @staticmethod
    def page_url(page: vyg.Page) -> str:
        """ URL of the page, the base of the relative URLs of its content. It is built here
        because build_url() uses the type, which is '_page' for disabled pages """
        course_name = urllib.parse.quote(page.get_course().name)
        return f'/page/{course_name}/{urllib.parse.quote(page.name)}'
