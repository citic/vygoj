""" The pages of courses (vyg.Page), e.g. lessons: their content, and the images, videos, and
subtitles of their folders """
import posixpath

import flask
from flask import current_app as app

import vyg
from content.document import CONTENT_SCRIPTS
from content.material_warnings import warning_texts
from content.repo_files import send_repo_file
from courses.course_controller import CourseController
from pages.page_loader import PageLoader, file_path
from repos.git_repo import GitError


class PageController:
    """ Shows the pages of courses: the content of the file of each one, converted to HTML, between
    the links to the materials before and after it in the course """

    @staticmethod
    def get_page(course_name: str, page_name: str):
        """ User asked for a page of a course """
        page = fetch_page(course_name, page_name)
        previous, following = CourseController.neighbors(page)
        return flask.render_template('page.html', it={
            'title': page.title or page.content_title or page.name,
            'user': flask.session.get('user'),
            'breadcrumbs': [
                { 'href': page.get_course().build_url(), 'text': course_name },
                { 'href': PageLoader.page_url(page), 'text': page.name },
            ],
            'page': page,
            # Problems of the file of the page, only for the professor of the course
            'warnings': warning_texts(page) if CourseController.is_owner(course_name) else [],
            # (number, material) of the materials before and after this one in the course, or None
            'previous': previous,
            'next': following,
            'scripts': [*CONTENT_SCRIPTS,
                '<script src="/js/site.js" type="module" async="async"></script>'],
        })

    @staticmethod
    def get_file(course_name: str, page_name: str, filename: str):
        """ Send an image, video, or subtitles of the folder of the file of the page, e.g. the
        video file_concept.mp4 of the page _lessons/file_concept.adoc, which is in _lessons/ """
        page = fetch_page(course_name, page_name)
        path = file_path(page)
        return send_repo_file(page.get_course(), posixpath.dirname(path) if path else None,
            filename)

def fetch_page(course_name: str, page_name: str) -> vyg.Page:
    """ Return the page in the version of its course that the logged user sees, with its file
    loaded, or abort with 404, or with 503 if git fails (e.g. it takes too long), which is not
    kept: the next request loads the page again """
    course = CourseController.find_course(course_name)
    if not course:
        flask.abort(404)
    page = course.find_symbol(page_name)
    if not page or not isinstance(page, vyg.Page):
        flask.abort(404)
    try:
        return PageLoader.load(page)
    except GitError:
        app.logger.exception('could not load the page %s of %s', page_name, course_name)
        flask.abort(503)
