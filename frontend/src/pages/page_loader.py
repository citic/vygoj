""" Loads the pages of courses: the file of each one, converted to HTML, in the version of its
course, a commit of its professor repo read from the objects of its clone (repos/git_tree.py),
with its banks of questions (question_reader.py). Pages in AsciiDoc are converted once per
version of their folder, and kept in the disk (page_cache.py) """
import posixpath
import sys
import urllib.parse

from flask import current_app as app

import vyg
from content.document import (FAILED, FORMATS, ConversionError, convert_asciidoc, convert_file,
    heading_levels, renumber_headings, take_title)
from content.material_cache import MaterialCache
from content.material_folder import MaterialFolder, course_tree, material_path
from content.material_warnings import PAGE_CATALOG_WARNINGS, add_catalog_warnings
from content.media_urls import MediaUrls
from courses.concept_map import attribute_concepts, entry_concepts, join_concepts
from pages.page_cache import PAGE_EXTENSIONS, PageCache, page_conversion_hash
from pages.question_reader import QuestionReader, place_banks, split_output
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
    """ Return the bytes of memory of a loaded page, almost all of them its texts: its content and
    its questions """
    texts = [page.content_title, *page.content_parts]
    for bank in page.banks:
        texts += [bank.title, bank.intro]
        for question in bank.questions:
            texts += question_texts(question)
    return sum(map(sys.getsizeof, texts))

def question_texts(question: vyg.Question) -> list:
    """ Return the texts of the question: its parts, options, categories and items of matrices, and
    explanations. The answer keys of its fields are small, up to MAX_FIELD_VALUES texts of up to
    MAX_TEXT_LENGTH characters """
    texts = [part.get('html', '') for part in question.parts]
    texts += [category for part in question.parts for category in part.get('categories') or ()]
    texts.append(question.get_feedback())
    for name, item in question.items.items():
        for position, option in enumerate(item.get('options', []), 1):
            texts += [option['html'], option['blocks'], question.option_feedback(name, position)]
        if item['kind'] == 'matrix':
            texts += [item['html'], item['blocks'], question.item_feedback(name)]
    return texts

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
        title, and its banks of questions. A file that cannot be loaded leaves the page empty,
        with a warning for the professor. Only load() calls it, on a copy that no other thread
        sees until it is loaded """
        add_catalog_warnings(page, PAGE_CATALOG_WARNINGS)
        path = file_path(page)
        folder = None
        if path is None:
            page.add_warning('page_out_of_repo' if page.file else 'no_page_file',
                {'file': page.file})
            output = ''
        else:
            folder = MaterialFolder(page, course_tree(page.get_course()), posixpath.dirname(path))
            output = PageLoader.convert(page, folder, posixpath.basename(path))
        # Answers and grades keep pages by name, as runs keep problems
        if not NAME_PATTERN.fullmatch(page.name):
            page.add_warning('invalid_page_name', {'name': page.name})
        # Only AsciiDoc has questions, in the output of its extension
        token, json_text, content = '', '', output
        if output and posixpath.splitext(path)[1] == '.adoc':
            try:
                token, json_text, content = split_output(output)
            except ValueError:
                app.logger.warning('page %s: asciidoctor gave no questions', page.name)
                page.add_warning('page_failed', {'file': page.file})
                content = ''
        files_url = f'{PageLoader.page_url(page)}/files/'
        media = MediaUrls(app.config['MEDIA_HOSTS'], page.get_media_url(), folder)
        def clean(html: str) -> str:
            return sanitize_html(html, files_url, media, page.get_course().commit)
        page.content_title, content = take_title(clean(content))
        # The headings of the questions are renumbered with the ones of the page, as one text
        levels = heading_levels(content) | heading_levels(json_text)
        banks, attribute = PageLoader.read_output(page, json_text, token,
            lambda html: renumber_headings(clean(html), levels))
        page.content_parts, page.banks = place_banks(renumber_headings(content, levels), token,
            banks)
        for code, params in media.warnings():
            page.add_warning(code, params)
        # The concepts of its entry in the catalog and of the attribute of its file, both
        page.concepts = join_concepts(page, entry_concepts(page, page.concepts),
            attribute_concepts(page, attribute, page.file))
        page.file_loaded = True

    @staticmethod
    def read_output(page: vyg.Page, json_text: str, token: str, clean) -> tuple:
        """ Return the banks of questions of the page in the given JSON of questions_block.rb, of
        the conversion of the given token, with their HTML cleaned by the given function, and the
        :concepts: attribute of its file (unchecked, None without it), or no banks and None, with
        a warning, if the JSON is not valid """
        if not json_text:
            return [], None
        try:
            data = vyg.from_json(json_text)
            return QuestionReader(page, clean, token).read_banks(data), data.get('concepts')
        except (ValueError, KeyError, TypeError, AttributeError):
            app.logger.exception('page %s: its questions could not be read', page.name)
            page.add_warning('page_failed', {'file': page.file})
            return [], None

    @staticmethod
    def convert(page: vyg.Page, folder: MaterialFolder, name: str) -> str:
        """ Return the HTML of the file of the given name of the folder of the page, not
        sanitized, after its questions in AsciiDoc (questions_block.rb), or an empty text with a
        warning for the professor if its format is not one of FORMATS, it does not exist, it
        cannot be loaded, or asciidoctor does not convert it. The files of its folder are its
        images, videos, audio, and the files that it includes. Raise GitError if git fails """
        extension = posixpath.splitext(name)[1][1:]
        if extension not in FORMATS:
            page.add_warning('unknown_page_format', {'file': page.file})
            return ''
        entry = folder.entry(name)
        if entry is None or entry.kind not in ('file', 'link'):
            page.add_warning('missing_page_file', {'file': page.file})
            return ''
        max_size = app.config['MAX_STATEMENT_SIZE']
        # A larger file or a symbolic link gets its own warning
        if not folder.loadable(name, max_size):
            return ''
        max_folder_size = app.config['MAX_PROBLEM_SIZE']
        if extension != 'adoc':
            return convert_file(folder, name, max_size, max_folder_size)
        try:
            return PageLoader.convert_asciidoc(page, folder, name)
        except ConversionError as error:
            page.add_warning(*error.warning(page.file, 'page_failed', max_folder_size))
            return ''

    @staticmethod
    def convert_asciidoc(page: vyg.Page, folder: MaterialFolder, name: str) -> str:
        """ Return the HTML of the AsciiDoc file of the given name of the folder of the page, from
        the cache of converted pages of its repo (page_cache.py), or else converted by asciidoctor
        and kept there. A page that asciidoctor rejected, e.g. it took too long, is not converted
        again until its folder or the converter change. Raise ConversionError if asciidoctor
        rejects it or cannot convert it, or GitError if git fails """
        cache = PageCache.of(page.get_course())
        conversion_hash = page_conversion_hash(folder, name)
        if conversion_hash is None:
            raise ConversionError(FAILED)
        content = cache.read(conversion_hash)
        if content is not None:
            return content
        reason = cache.rejected(conversion_hash)
        if reason:
            raise ConversionError(reason)
        try:
            content = convert_asciidoc(folder, name, app.config['MAX_STATEMENT_SIZE'],
                app.config['MAX_PROBLEM_SIZE'], PAGE_EXTENSIONS)
        except ConversionError as error:
            # A failure that may not repeat, e.g. asciidoctor is not installed, is not kept
            if error.rejected:
                cache.reject(conversion_hash, error.reason)
            raise
        cache.store(conversion_hash, content)
        return content

    @staticmethod
    def page_url(page: vyg.Page) -> str:
        """ URL of the page, the base of the relative URLs of its content. It is built here
        because build_url() uses the type, which is '_page' for disabled pages """
        course_name = urllib.parse.quote(page.get_course().name)
        return f'/page/{course_name}/{urllib.parse.quote(page.name)}'
