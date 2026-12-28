""" The information of a page of a course for the side panel of the course contents
(static/js/components/side-panel.js): its concepts, its points, and how many questions each student
answers in it, which templates/page_info.html shows as an HTML fragment, as the information of a
problem (problems/problem_info.py) """
import flask
from flask_babel import get_locale

import vyg
from activity_log import log_event
from courses.course_controller import CourseController
from courses.course_viewer import CourseViewer
from courses.material_concepts import material_concepts
from courses.material_points import normal_points, page_media
from pages.page_controller import fetch_page

class PageInfoController:
    """ The information panel of the pages """

    @staticmethod
    def get_info(course_name: str, page_name: str):
        """ Answer the information of the page in the version of its course that the logged user
        sees, as an HTML fragment, or 404 or 403 as the page (fetch_page()). Opening it is an info
        event of the activity log """
        page, section_code = fetch_page(course_name, page_name)
        log_event('info', course=course_name, section_code=section_code, material=page_name,
            type='page')
        return flask.render_template('page_info.html',
            it={ **page_info(page, checked=CourseViewer.of(course_name).is_owner),
                # The section that the links of the concepts keep
                'chosen_section': CourseController.chosen_section(course_name, section_code) })

def page_info(page: vyg.Page, checked: bool) -> dict:
    """ Return the information of the loaded page for templates/page_info.html: its title, what it
    plays, the name of its course, its concepts, as the ones of a problem, with the ones that the
    map of the course lacks marked for its professor (checked), its points, and the questions that
    each student gets, the ones drawn from its banks, with the ones of surveys, which have no
    points, apart. It tells no more of the questions: their texts and keys are for the page """
    return {
        'title': page.title or page.content_title or page.name,
        'media': page_media(page),
        'course_name': page.get_course().name,
        'concepts': material_concepts(page, str(get_locale()), checked),
        'points': normal_points(page.calculate_total_points()),
        'questions': sum(bank.choose for bank in page.banks if not bank.survey),
        'survey_questions': sum(bank.choose for bank in page.banks if bank.survey),
    }
