""" The pages of courses (vyg.Page), e.g. lessons: their content, the questions that students answer
in them, and the images, videos, audio, and subtitles of their folders """
import datetime
import posixpath

import flask
from flask import current_app as app
from flask_babel import gettext
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

import vyg
from activity_log import log_event
from content.document import CONTENT_SCRIPTS
from content.material_warnings import warning_text, warning_texts
from content.repo_files import send_repo_file
from courses.chosen_version import ChosenVersion
from courses.course_controller import CourseController, file_version, shown_version
from courses.course_section import CourseSection, with_version
from courses.course_viewer import CourseViewer, owns_version
from courses.grade_history import store_grade
from courses.material_access import Attempt, MaterialAccess, enter_course
from courses.other_version import OtherVersion
from db import db
from pages.answer import Answer
from pages.fields import MAX_TEXT_LENGTH
from pages.page_changes import version_changes
from pages.page_loader import PageLoader, file_path
from pages.questions import PageQuestions
from pages.shared_questions import open_questions, same_questions, shared_question
from pages.survey_results import survey_results
from repos.git_repo import GitError
from repos.student_repo import NAME_PATTERN
from users import User


class PageController:
    """ Shows the pages of courses: the content of the file of each one, converted to HTML, with
    the questions drawn for the user, between the links to the materials before and after it in
    the course, and grades the answers to the questions """

    @staticmethod
    def get_page(course_name: str, page_name: str, review=None):
        """ Answer the page of a course with the questions of the logged user in their section, in
        the version of the section that the professor chose in the course page, if any, or with the
        ones of the student of the review (StudentReview of courses/student_review.py),
        whose professor sees their answers read only, and their answer keys behind a button """
        page, section_code = (review.load_page(page_name) if review
            else fetch_page(course_name, page_name))
        student = review.student if review else None
        access = MaterialAccess.of_user(page, review)
        previous, following = CourseController.neighbors(page, section_code, access.unopened())
        version = None if review else chosen_page(page, section_code)
        chosen = None if review else CourseController.chosen_version(course_name, section_code)
        questions = page_questions(page, section_code, student, access.read_only(), version)
        is_owner = owns_version(page.get_course())
        taught_codes = CourseViewer(course_name).taught_codes(page.get_course())
        return flask.render_template('page.html', it={
            'title': page.title or page.content_title or page.name,
            'user': flask.session.get('user'),
            'breadcrumbs': review.breadcrumbs(page) if review else [
                { 'href': with_version(page.get_course().build_url(), chosen),
                    'text': course_name },
                { 'href': with_version(PageLoader.page_url(page), chosen), 'text': page.name },
            ],
            # The section or repo that the professor chose in the course page, where the links go
            # back, and its version of the page compared with the one that they usually see, or None
            'chosen': chosen,
            'chosen_version': version,
            'page': page,
            'review': review,
            # Its dates, and whether its questions take no more answers
            **access.page_view(),
            # A review shows the answer keys of the questions that have them behind a button
            'answer_keys': bool(review) and any(not bank.survey for bank in page.banks),
            # The banks of the page with the questions drawn for the user, the points that they
            # earned, and the points of the page
            'banks': questions.bank_views(),
            'earned_points': questions.earned_points(),
            'points': page.calculate_total_points(),
            # A review takes no answers: its page only answers GET, so a form sent there fails
            'answer_url': review.url(page) if review else answer_url(page, section_code),
            # The code of the section of the answers of the user, which their forms send, and the
            # other section that they take at once, where their answers may count too, or None if
            # they take one, or if no question takes answers
            'section_code': None if review else section_code,
            'other': (None if questions.read_only or not open_questions(questions)
                else other_page(questions, section_code)[0]),
            # Only for the owner of the repo of the course, who may fix them: the problems of the
            # file of the page, and the changes of its questions that affect the answers of the
            # sections that show another version of it, only in the last version, not in the one
            # of a section
            'warnings': warning_texts(page) + (
                [] if review or isinstance(chosen, CourseSection) else [
                warning_text(code, params) for code, params in version_changes(page)])
                if is_owner else [],
            # The results of the surveys of the page in the sections that the professor teaches
            # with the repo of the page, one per bank (None if it is not a survey), except in a
            # review, which shows the answers of one student
            'survey_results': (survey_results(page, taught_codes)
                if (is_owner or taught_codes) and not review
                else [None] * len(page.banks)),
            # (number, material) of the materials before and after this one in the course, or None
            'previous': previous,
            'next': following,
            'scripts': [*CONTENT_SCRIPTS,
                '<script src="/js/page/page.js" type="module" async="async"></script>',
                '<script src="/js/site.js" type="module" async="async"></script>'],
        })

    @staticmethod
    def get_file(course_name: str, page_name: str, filename: str):
        """ Send an image, video, audio, or subtitles of the folder of the file of the page, e.g.
        the video file_concept.mp4 of the page _lessons/file_concept.adoc, which is in _lessons/, in
        the version of the page (file_version()) """
        page, _ = fetch_page(course_name, page_name, find_version=file_version)
        path = file_path(page)
        return send_repo_file(page.get_course(), posixpath.dirname(path) if path else None,
            filename)

    @staticmethod
    def post_answer(course_name: str, page_name: str):
        """ User answered a question of a page (its form: question, and answer:<item> for each
        item): store and grade a new attempt, and the grade of the page, also in the other section
        that they take at once, if it counts there (share_answer()), and answer the question
        in its new state, as HTML in JSON for the script of the page ({html, page_points}, the
        text of the points of the page), or else with a redirect to the question. An answer that
        arrives before the page opens or after its deadline is rejected, and so is the one of a
        professor in the version of a section whose questions are not the last ones """
        name = flask.request.form.get('question', '')
        # The name is not checked yet, and the log keeps only the ones that a question may have
        attempt = Attempt('answer', vyg.TsvLog.now(), { 'question': name }
            if NAME_PATTERN.fullmatch(name) else {}, flask.request.form.get('section_code'))
        page, section_code = fetch_page(course_name, page_name, attempt)
        questions = page_questions(page, section_code, version=chosen_page(page, section_code))
        bank, question = page.find_question(name)
        if not question or not questions.is_drawn(question):
            return answer_error(page, section_code,
                gettext('This question is not in the page.'), 404)
        if questions.read_only or questions.state(question).closed():
            return answer_error(page, section_code,
                gettext('This question takes no more answers.'), 409)
        values, invalid = form_values(questions, question)
        if invalid:
            return answer_error(page, section_code, invalid_value_message(invalid), 400)
        # Found before the answer is stored: an error of the other version loses no attempt
        others = other_page(questions, section_code, attempt.arrived)
        answers = store_attempt(questions, section_code, question, values)
        if answers is None:
            return answer_error(page, section_code,
                gettext('This attempt was already answered: reload the page.'), 409)
        data = {
            'course_commit': page.get_course().commit,
            'question': question.name,
            'attempt': questions.state(question).used(),
            'values': values,
            'scores': { name: score for name, (_, score) in answers.items() },
            'grade': round(questions.grade(), 2),
            **share_answer(*others, questions, question, values),
        }
        # Nobody can tell the answers of an anonymous survey from the log: only the database has
        # them, and the professor sees only their totals
        if bank.anonymous:
            del data['values'], data['scores']
        log_event('answer', data, course=course_name, section_code=section_code,
            material=page.name, type='page')
        if not wants_json():
            return flask.redirect(
                f'{shown_url(page, section_code)}#question_{question.name}', 303)
        return flask.jsonify({
            'html': flask.render_template('question.html',
                question=questions.question_view(question),
                answer_url=answer_url(page, section_code), section_code=section_code),
            'page_points': gettext('%(earned)s/%(total)s points',
                earned=questions.earned_points(), total=page.calculate_total_points()),
        })

def form_values(questions: PageQuestions, question: vyg.Question) -> tuple:
    """ Return the values of the items of the question drawn for the user in the form of the
    request ({name: value}), and None, or else None and the kind of an item without a valid
    value """
    return questions.state(question).next_values({ name: questions.parse_value(question, name,
        flask.request.form.get(f'answer:{name}')) for name in question.items })

def fetch_page(course_name: str, page_name: str, attempt: Attempt = None,
        find_version=shown_version) -> tuple:
    """ Return the page in the version of its course that the logged user sees, with its file
    loaded, and the code of the section of their answers (see shown_version(), or find_version for
    its media files), or abort with 404, or with 503 if git fails (e.g. it takes too long), which is
    not kept: the next request loads the page again. A page that its dates do not let the students
    of a section open now, or answer with the given attempt, is 403 (MaterialAccess.check()). An
    attempt from the page of another section is 409 (enter_course()) """
    course, section, section_code = enter_course(course_name, attempt, find_version)
    page = course.find_symbol(page_name)
    if not page or not isinstance(page, vyg.Page):
        flask.abort(404)
    MaterialAccess(page, section, section_code, attempt and attempt.arrived).check(attempt)
    try:
        return PageLoader.load(page), section_code
    except GitError:
        app.logger.exception('could not load the page %s of %s', page_name, course_name)
        flask.abort(503)

def page_questions(page: vyg.Page, section_code: str, student: User = None,
        overdue: bool = False, version: ChosenVersion = None) -> PageQuestions:
    """ Return the questions of the page drawn for the logged user (or for the given student, whom
    their professor reviews, with the answer keys), with their answers in the section of the
    given code, read only if the user may not solve the page anymore (overdue: its deadline passed,
    or its section is archived). The ones of a version of the page that the professor chose, whose
    answers do not count in the one that they usually see, are read only too, and without the
    answers of the professor, which are the ones of the latter """
    if version and not version.counts():
        return PageQuestions(page, flask.session['user']['email'], {}, overdue=True)
    user_id, username = ((student.id, student.username) if student
        else (User.logged_id(), flask.session['user']['email']))
    answers = Answer.load(user_id, page.get_course().name, section_code,
        page.name) if page.banks else {}
    return PageQuestions(page, username, answers, review=student is not None, overdue=overdue)

def chosen_page(page: vyg.Page, section_code: str) -> ChosenVersion | None:
    """ Return the version of the loaded page of the section that its professor chose, compared with
    the one that they usually see, whose questions take answers only if both have the same ones
    (same_questions()), or None if they chose none (ChosenVersion.find()). Their answers and their
    grade are the ones of the latter: in another one, a stored answer could point to another
    option """
    chosen = ChosenVersion.find(page, section_code, PageLoader.load)
    if chosen and chosen.usual:
        names = [question.name for bank in page.banks for question in bank.questions]
        chosen.share(names if same_questions(page, chosen.usual) else [], len(names))
    return chosen

def other_page(questions: PageQuestions, section_code: str,
        now: datetime.datetime = None) -> tuple:
    """ Return the version of the page of the questions in the other section that the logged user
    takes at once with the one of the given code, at the moment now (this one by default), or why
    their answers do not count there, and its questions drawn for them, or None instead of each one
    that there is not. A page counts there while it has an open question that both pages share
    (shared_question()) """
    other = OtherVersion.find(questions.page, section_code, PageLoader.load, now)
    if not other or not other.counts():
        return other, None
    other_questions = page_questions(other.material, other.code)
    opened = open_questions(questions)
    other.share([question.name for question in opened
        if shared_question(question, questions, other_questions)], len(opened))
    return other, other_questions

def share_answer(other: OtherVersion | None, other_questions: PageQuestions | None,
        questions: PageQuestions, question: vyg.Question, values: dict) -> dict:
    """ Store the values that the user gave to the question ({name: value}) as their next attempt in
    the other section too (other_page()), if it takes them, scored and graded by its own version of
    the page. Return the data of the log with the code of that section and the grade of the page
    there, or none if it does not keep the answer. The answer is already stored in the section that
    the user sees, so an error here is only logged: failing the request would make the student
    answer again """
    if not other or question.name not in other.shared:
        return {}
    shared = shared_question(question, questions, other_questions)
    # E.g. an option that failed there: repeating it would lose an attempt
    values, invalid = other_questions.state(shared).next_values(values)
    if invalid:
        return {}
    try:
        stored = store_attempt(other_questions, other.code, shared, values)
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception('could not store an answer of %s in the section %s',
            other.material.name, other.code)
        return {}
    return { 'shared_section_code': other.code,
        'shared_grade': round(other_questions.grade(), 2) } if stored else {}

def store_attempt(questions: PageQuestions, section_code: str, question: vyg.Question,
        values: dict) -> dict | None:
    """ Store the given values of the items of the question ({name: value}) as the next attempt of
    the logged user in the section of the given code, with the new grade of the page, commit them,
    and update the state of the question. Return the answers of the attempt, as store_answers(), or
    None if another request stored it first """
    page = questions.page
    state = questions.state(question)
    number = state.next_attempt()
    answers = store_answers(page, section_code, question, values, number)
    if answers is None:
        return None
    questions.update(question, { **state.answers, number: answers })
    # A page of surveys only has no points to grade, and the answers are committed without it
    if page.calculate_total_points():
        store_grade(page.get_course().name, section_code, page.name, questions.grade())
    db.session.commit()
    return answers

def store_answers(page: vyg.Page, section_code: str, question: vyg.Question, values: dict,
        number: int) -> dict | None:
    """ Store the given values of the items of the question ({name: value}) of the page as
    the attempt of the given number of the logged user, and return its answers as {name: (value,
    score)}, or None if another request stored that attempt first. The caller commits them, with
    the grade of the page (store_grade()) """
    now = datetime.datetime.now(datetime.timezone.utc)
    user_id = User.logged_id()
    answers = { name: (value, PageQuestions.score(question, name, value))
        for name, value in values.items() }
    db.session.add_all(Answer(user_id=user_id, course=page.get_course().name,
        section_code=section_code, page=page.name, question=question.name, item=name,
        attempt=number, value=value, score=score, time=now)
        for name, (value, score) in answers.items())
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        return None
    return answers

def shown_url(page: vyg.Page, section_code: str, path: str = '') -> str:
    """ URL of the page, or of a path below it, in the version that the logged user sees, whose
    answers are in the section of the given code: with the one that the professor chose, if any """
    return with_version(f'{PageLoader.page_url(page)}{path}',
        CourseController.chosen_version(page.get_course().name, section_code))

def answer_url(page: vyg.Page, section_code: str) -> str:
    """ URL where the forms of the questions of the page send the answers of the logged user, which
    are in the section of the given code """
    return shown_url(page, section_code, '/answer')

def answer_error(page: vyg.Page, section_code: str, message: str, status: int):
    """ Answer an error of an answer to a question of the page of the logged user, whose answers
    are in the section of the given code: as JSON for the script of the page ({error: message}), or
    else with the message and a redirect to the page """
    if wants_json():
        return flask.jsonify({ 'error': message }), status
    flask.flash(message, 'warning')
    return flask.redirect(shown_url(page, section_code), 303)

def invalid_value_message(kind: str) -> str:
    """ Return the message of an answer without a valid value of an item of the given kind """
    if kind == 'matrix':
        return gettext('Choose an answer for each item.')
    if kind == 'number':
        return gettext('Write a number in each number field, e.g. 3.14 or 3,14.')
    if kind == 'text':
        return gettext('Write a text of up to %(count)s characters in each text field.',
            count=MAX_TEXT_LENGTH)
    return gettext('Choose an option of each question.')

def wants_json() -> bool:
    """ True if the request asks for JSON (the script of the page), not for a page """
    return flask.request.accept_mimetypes.best_match(['text/html',
        'application/json']) == 'application/json'
