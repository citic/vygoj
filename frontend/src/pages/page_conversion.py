""" Converts the pages in AsciiDoc of a commit of a professor repo that its cache does not have
(page_cache.py), in one process of asciidoctor for all of them, after the pull job brings the
commit (repos/repo_jobs.py), so students and professors never wait for their conversion, and
removes from the cache the conversions that no version in use needs: the ones of the main branch
and of the commits of the sections. The update of a section needs nothing else: a section can
only move to the commit of the last pull """

import os
import posixpath
import tempfile
import time

from flask import current_app as app

import vyg
from content.document import LARGE, convert_asciidoc_files, read_html, write_folder
from content.material_folder import MaterialFolder
from courses.repo_course import parse_courses
from pages.page_cache import PAGE_EXTENSIONS, PageCache, page_conversion_hash
from pages.page_loader import file_path
from repos.git_tree import GitTree
from repos.professor_repo import CloneError, CourseRepo


def prepare_pages(clone: CourseRepo, commit: str, courses: list, deadline: float) -> int:
    """ Convert the pages of the given courses of the commit of the clone that its cache does not
    have, until the deadline (of time.monotonic()), and then remove from its cache the
    conversions that neither the commit nor the commits of its sections use. Return the number of
    pages converted. Raise GitError if git fails, or OSError if the files cannot be written """
    cache = PageCache(clone.cache_folder())
    pages = asciidoc_pages(clone, commit, courses)
    converted = convert_pages(cache, { conversion_hash: page
        for conversion_hash, page in pages.items() if not cache.has(conversion_hash) }, deadline)
    used = set(pages)
    for section_commit in set(clone.section_commits()) - {commit}:
        try:
            catalog, _ = clone.read_catalog(section_commit)
        except CloneError:
            # A commit without a valid configuration file has no pages
            continue
        section_courses, _ = parse_courses(catalog, clone.path)
        used |= asciidoc_pages(clone, section_commit, list(section_courses.values())).keys()
    cache.clean(used)
    return converted

def asciidoc_pages(clone: CourseRepo, commit: str, courses: list) -> dict:
    """ Return the pages in AsciiDoc of the given courses of the commit of the clone that can be
    loaded, as {hash of their conversion: (MaterialFolder, name of their file)}: pages of the
    same file share its conversion. Raise GitError if git fails """
    tree = GitTree(clone.path, commit)
    max_size = app.config['MAX_STATEMENT_SIZE']
    pages = {}
    for course in courses:
        for page in course_pages(course):
            path = file_path(page)
            if path is None or posixpath.splitext(path)[1] != '.adoc':
                continue
            folder_path, name = posixpath.split(path)
            folder = MaterialFolder(page, tree, folder_path)
            if folder.loadable(name, max_size):
                conversion_hash = page_conversion_hash(folder, name)
                if conversion_hash:
                    pages[conversion_hash] = (folder, name)
    return pages

def course_pages(material: vyg.Material):
    """ Yield the pages inside the material, e.g. a course """
    for child in material.contents:
        if isinstance(child, vyg.Page):
            yield child
        yield from course_pages(child)

def convert_pages(cache: PageCache, pages: dict, deadline: float) -> int:
    """ Convert the given pages ({conversion hash: (MaterialFolder, name of their file)}) until the
    deadline (of time.monotonic()), and keep them in the cache. Return the number of pages
    converted. Raise GitError if git fails, or OSError if the files cannot be written """
    # The pages of each folder, which is written once for all of them: the lessons of a section
    # often share a folder
    folders = {}
    for conversion_hash, (folder, name) in pages.items():
        folders.setdefault(folder.path, (folder, {}))[1][name] = conversion_hash
    pending = list(folders.values())
    converted = 0
    while pending and deadline > time.monotonic():
        with tempfile.TemporaryDirectory() as root:
            hashes = write_batch(root, pending)
            for path, html_file, reason in convert_asciidoc_files(root, list(hashes), deadline,
                    PAGE_EXTENSIONS):
                html = html_file and read_html(html_file, app.config['MAX_PROBLEM_SIZE'])
                if html is None:
                    cache.reject(hashes[path], reason or LARGE)
                else:
                    cache.store(hashes[path], html)
                    converted += 1
    return converted

def write_batch(root: str, pending: list) -> dict:
    """ Write the first folders of the pending ones ([(MaterialFolder, {name of a page: conversion
    hash})]) into the root folder of the disk, each one in a folder named after its number, up
    to about MAX_PROBLEM_SIZE bytes, and take them out of the pending ones. A batch is bounded
    however many folders the commit has, e.g. folders that share a large file, which git keeps
    once. Return the conversion hashes of their pages by their paths in the root. Raise
    GitError if git fails, or OSError if the files cannot be written """
    max_size, max_folder_size = app.config['MAX_STATEMENT_SIZE'], app.config['MAX_PROBLEM_SIZE']
    hashes, size, written = {}, 0, 0
    while pending and size < max_folder_size:
        folder, names = pending.pop(0)
        size += write_folder(folder, list(names), os.path.join(root, str(written)), max_size,
            max_folder_size)
        hashes |= { f'{written}/{name}': conversion_hash
            for name, conversion_hash in names.items() }
        written += 1
    return hashes
