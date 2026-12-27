""" Start frontend execution """
import datetime
import os
import re
import flask
from flask.json.provider import DefaultJSONProvider
from flask_babel import Babel, get_locale, gettext
from flask_migrate import Migrate
from flask_squeeze import Squeeze
from flask_wtf.csrf import CSRFError, CSRFProtect
from flask_talisman import Talisman
from werkzeug.middleware.proxy_fix import ProxyFix

import vyg
from admin import UserAdminController
from avatars import avatar_url
from backends import Backends
from browser_storage import storage_owner
from content.media_urls import check_config as check_media_config, csp_sources
from courses.assistant_controller import AssistantController
from courses.course_controller import CourseController
from courses.course_section import DURATIONS, MODALITIES, with_section
from courses.deadline_controller import DeadlineController
from courses.instructor import course_instructors
from courses.material_points import grade_level
from courses.section_calendar import check_config as check_calendar_config
from courses.roster_controller import RosterController
from courses.section_controller import SectionController
from courses.section_removal import SectionRemovalController
from courses.section_invitation import accept_invitations
from courses.section_student import SectionStudentController
from courses.student_review import ReviewController
from courses.student_sections import SectionChoiceController
from limits import Limits
from pages.page_controller import PageController
from pages.page_info import PageInfoController
from reports import ReportController
from problems.problem_controller import (ProblemController, lang_server_http_url,
    lang_server_status_url, user_tests)
from problems.problem_info import ProblemInfoController
from profiles.user_page import UserPageController
from degrees.curriculum_controller import CurriculumController
from degrees.degree_controller import DegreeController
from degrees.emphasis_controller import EmphasisController
from degrees.plan_import_controller import PlanImportController
from repos.repo_controller import RepoController
from repos.repo_jobs import check_config as check_repo_config
from resumes.resume_controller import ResumeController
from runs import check_config as check_runs_config
from settings import (SettingsError, config_file as settings_file, load_settings,
    show_settings_errors)
from sso import SsoAdminController, SsoController, SsoProvider
from users import (DEFAULT_FONT, FONTS, ROLES, TRANSLATIONS_FOLDER, User, UserForm,
    client_translations, font_url, log_out, refresh_session, require_login, select_language)
from units.calendar_controller import CalendarController
from units.head_search import HeadController
from units.import_controller import ImportController
from units.unit_controller import UnitController
from units.unit_sections import UnitSectionController
from units.unit_logo import logo_src, logo_unit, send_logo
from units.unit_search import UnitSearchController
from user_sessions import SessionController, activity_interval
from user_sessions import check_config as check_session_config
from db import db
from activity_log import LogController, add_listener, log_event
from daily_activity import count_event

# Web application ---------------------------------------------------------------------------------

# Directories for templates, static files, are relative to parent folder instead of src/
app_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
template_path = os.path.join(app_path, 'templates/')
static_path = os.path.join(app_path, 'static/')

# Flask web application instance requires the name of the application (this filename)
app = flask.Flask(__name__, template_folder=template_path,
        static_url_path='', static_folder=static_path)

# Every page uses the font chosen by the user, base.html loads it with these names
app.jinja_env.globals.update(FONTS=FONTS, DEFAULT_FONT=DEFAULT_FONT, font_url=font_url,
    ROLES=ROLES)
# The lists of sections of the home page show the names of their durations and modalities
app.jinja_env.globals.update(SECTION_DURATIONS=DURATIONS, SECTION_MODALITIES=MODALITIES)
# The links between a course and its problems and pages keep the section that its professor chose
app.jinja_env.globals.update(with_section=with_section)
# Grades and progress take the color of their level (data-grade-level of site.css)
app.jinja_env.globals.update(grade_level=grade_level)
# The pages of a logged user tell the owner of the data that they keep in the browser
# (data-storage-owner of base.html, browser_storage.py), and how often they tell the activity of
# the user (user_sessions.py)
app.jinja_env.globals.update(storage_owner=storage_owner, activity_interval=activity_interval)
# The header, and the pages with students or users, show their avatars (avatars.py)
app.jinja_env.globals.update(avatar_url=avatar_url)
# The pages with academic units show their logos (units/unit_logo.py)
app.jinja_env.globals.update(logo_src=logo_src, logo_unit=logo_unit)
# The header of a course shows the names of its instructors (courses/instructor.py)
app.jinja_env.globals.update(course_instructors=course_instructors)

# The footer of every page shows the version of the frontend (e.g. '0.2.0') and its commit (e.g.
# 'ce271b1 2026-11-23'), which the make rules that run the server set (APP_VERSION and APP_COMMIT
# in common/Makefile), and the ones of the language server of the user, which site.js asks for
app.jinja_env.globals.update(VERSION=os.environ.get('VYGOJ_VERSION', ''),
    COMMIT=os.environ.get('VYGOJ_COMMIT', ''), lang_server_status_url=lang_server_status_url)

# Texts of the interface marked with _() are shown in the language chosen by the user or by the
# browser. Their translations are in translations/ (see "Translations" in design/readme.adoc), and
# base.html writes the language in <html lang>, which static/js/i18n.js reads
babel = Babel(app, locale_selector=select_language,
    default_translation_directories=TRANSLATIONS_FOLDER)
app.jinja_env.globals.update(get_locale=get_locale)

# Compress responses (bzip) and minify static files
squeeze = Squeeze(app)

# Provide security headers to mitigate attacks. Problem statements come from course repos and are
# shown as HTML, so the policy must stop the scripts they could carry. Scripts may only come from
# files of this site and the CDNs that the pages use (no 'unsafe-inline', so no <script> blocks,
# onclick attributes, or javascript: URLs run). Styles keep 'unsafe-inline' because Monaco,
# MathJax, and Mermaid inject <style> elements. Other resources (frames, images...) follow
# default-src
cdn = {
    'default-src': ("'self'"
                    ' *.google-analytics.com'
                    ' *.googleanalytics.com'
                    ' *.gstatic.com'
                    ' ajax.googleapis.com'
                    ' cdn.jsdelivr.net'
                    ' cdnjs.cloudflare.com'
                    ' esm.sh'
                    ' fonts.googleapis.com'
                    ' themes.googleusercontent.com'
                    ' www.google.com'
                    ' www.youtube.com'),
    'script-src': "'self' cdn.jsdelivr.net cdnjs.cloudflare.com esm.sh",
    'style-src': ("'self' 'unsafe-inline' cdn.jsdelivr.net cdnjs.cloudflare.com esm.sh"
                  ' fonts.googleapis.com'),
    'img-src': "'self' data:",
    'font-src': "'self' data: *.gstatic.com cdn.jsdelivr.net",
    'worker-src': 'blob: esm.sh',
    # Pages have no frames, and videos and audio may only be files of this site (the folders of
    # problems and of pages) and, as images, of the media servers of MEDIA_HOSTS, added below.
    # Browsers enforce these rules even if the sanitizer of statements failed
    'frame-src': "'none'",
    'media-src': "'self'",
    # Plugins (<object>, <embed>) are not used and can run code outside the policy
    'object-src': "'none'",
    # A <base> element injected in a statement could redirect the relative URLs of the scripts
    'base-uri': "'self'",
    # Forms may only be sent to this site, so injected forms cannot steal what students type
    'form-action': "'self'",
    # Only this site may embed its pages, against clickjacking (as X-Frame-Options: SAMEORIGIN)
    'frame-ancestors': "'self'",
}
talisman = Talisman(app, content_security_policy=cdn,
    # Do not serve information about who linked to this page, only the site
    referrer_policy='strict-origin',
    # Disable browser features that we do not use, also for third parties
    permissions_policy={'camera': '()', 'geolocation': '()', 'microphone': '()'},
    # Browsers may only use HTTPS for this site, and its subdomains, as before this package
    strict_transport_security_preload=True)

# Images of the folders of problems and pages are written by course authors. An SVG may have
# scripts: they do not run inside an <img>, but they would run if a student opened the image URL.
# This policy for those files allows only styles and images, and the sandbox treats them as coming
# from another origin
FILE_CSP = {
    'default-src': "'none'",
    'img-src': "'self' data:",
    'style-src': "'unsafe-inline'",
    'sandbox': '',
}

# The defaults, replaced by the settings of this server, if any (settings.py). A setting that is
# not valid stops the server with its message, without traceback
show_settings_errors()
load_settings(app.config)
config_file = settings_file()

# The key that signs session cookies. The session holds the logged user and their role, so anyone
# who knows or guesses the key can forge a session of any user, including administrators
MIN_SECRET_KEY_LENGTH = 32
# The public example key of an old configuration file
EXAMPLE_SECRET_KEY = 'A very large and random string that is hard to guess.'

def check_secret_key(secret_key):
    """ Stop the server if the session key is missing, the one of the example file, or short """
    if (not isinstance(secret_key, str) or secret_key == EXAMPLE_SECRET_KEY
            or len(secret_key) < MIN_SECRET_KEY_LENGTH):
        raise SettingsError(f'SECRET_KEY in {config_file} must be a random string of at least '
            f'{MIN_SECRET_KEY_LENGTH} characters, make config adds one')

check_secret_key(app.config['SECRET_KEY'])
# Invalid limits of runs would fail every run, so the server does not start with them
Limits.check_config(app.config)
# Invalid limits of the jobs of student repos would fail them, or let them use the server freely
check_repo_config(app.config)
# Invalid limits of the runs of users would fail every run, or let users take the backends
check_runs_config(app.config)
# Invalid settings of the calendars would fail the pages with the dates of the sections
check_calendar_config(app.config)
# Invalid durations of the sessions would end them at once, or never. The cookie of a trusted
# session lasts as long as it may go without use (user_sessions.py), and the others end with the
# browser. Flask also refuses the cookies signed before that time
check_session_config(app.config)
app.config['PERMANENT_SESSION_LIFETIME'] = datetime.timedelta(
    days=app.config['TRUSTED_SESSION_DAYS'])

# Behind a reverse proxy, every request comes from the address of the proxy, which adds the address
# of the client to the X-Forwarded-For header. TRUSTED_PROXIES is the number of proxies that add
# it. With 0 (clients connect directly) the header is ignored, because clients could fake it
trusted_proxies = app.config['TRUSTED_PROXIES']
if not isinstance(trusted_proxies, int) or trusted_proxies < 0:
    raise SettingsError(f'TRUSTED_PROXIES in {config_file} must be an integer >= 0')
if trusted_proxies:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=trusted_proxies)

# Runs and the status of the judge need at least one backend
backends = app.config['BACKENDS']
if (not isinstance(backends, list) or not backends
        or not all(isinstance(uri, str) for uri in backends)):
    raise SettingsError(f'BACKENDS in {config_file} must be a list of at least one URI')

# The code editor connects to a language server with keys signed with the secret shared with them,
# so the secret must be hard to guess, and the pages may connect to their addresses, besides the
# ones of default-src, which connect-src followed: the WebSocket of the editor, and the HTTP one of
# the status that the footer shows. Addresses with spaces, commas, or semicolons would add other
# sources or directives to the CSP
lang_servers = app.config['LANG_SERVERS']
if (not isinstance(lang_servers, list) or not all(
        isinstance(url, str) and url and not re.search(r'[\s,;]', url) for url in lang_servers)):
    raise SettingsError(f'LANG_SERVERS in {config_file} must be a list of addresses')
if lang_servers:
    if (not isinstance(app.config['LANG_SERVER_SECRET'], str)
            or len(app.config['LANG_SERVER_SECRET']) < MIN_SECRET_KEY_LENGTH):
        raise SettingsError(f'LANG_SERVER_SECRET in {config_file} must be a random string of at '
            f'least {MIN_SECRET_KEY_LENGTH} characters, the same of the language servers')
    talisman.content_security_policy['connect-src'] = ' '.join([cdn['default-src'], *lang_servers,
        *map(lang_server_http_url, lang_servers)])

# Statements and pages show the images, videos, and audio of the media servers that the
# administrator allows, which the sanitizer checks too (content/media_urls.py). The scripts and
# frames of those servers stay forbidden
check_media_config(app.config)
for directive in ('img-src', 'media-src'):
    talisman.content_security_policy[directive] = ' '.join([cdn[directive],
        *csp_sources(app.config['MEDIA_HOSTS'])])

# Single sign-on providers send users back to callback URLs of SITE_URL, and use their secrets
if not isinstance(app.config['SITE_URL'], str):
    raise SettingsError(f'SITE_URL in {config_file} must be a string')
if not isinstance(app.config['SSO_CLIENT_SECRETS'], dict):
    raise SettingsError(f'SSO_CLIENT_SECRETS in {config_file} must be a dictionary')

# Database ----------------------------------------------------------------------------------------

# Disable watching object changes to reduce resource consumption
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
# Only send session cookies over HTTPS connections
app.config['SESSION_COOKIE_SECURE'] = True
# Do not allow JavaScript to access the session cookie
app.config['SESSION_COOKIE_HTTPONLY'] = True
# Browsers do not send the session cookie in POST requests started by other sites (defense in
# depth against cross-site request forgery, the CSRF tokens below are the main protection)
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
# Reject larger request bodies (HTTP 413) before reading them, so a client cannot exhaust the
# memory of the server, the logs, or the backends. The largest is a run: JSON escapes new lines,
# quotes, and backslashes, so its solution takes up to twice its bytes, and the rest of the run
# fits in 1 MiB, as the files of the forms (e.g. the users imported by an administrator). Flask
# defines it as None (no limit), so it is assigned, not set by default
app.config['MAX_CONTENT_LENGTH'] = 2 * app.config['MAX_SOLUTION_SIZE'] + 2**20

class BoundedJSONProvider(DefaultJSONProvider):
    """ The JSON of Flask, which parses the bodies of requests (flask.request.get_json()) with
    vyg.from_json(), so a body nested more than vyg.MAX_JSON_DEPTH levels is not valid JSON """

    def loads(self, s: str | bytes, **kwargs) -> object:
        """ Return the value of the JSON text, or raise ValueError if it is not valid or nests
        too deep. Flask passes no options to parse requests """
        if kwargs:
            raise TypeError(f'unexpected options of JSON: {", ".join(kwargs)}')
        return vyg.from_json(s)

# Bodies of the browser are untrusted: values nested too deep would fail the code that copies,
# compares, or walks them. get_json() answers None to invalid JSON, so the routes answer it as such
app.json = BoundedJSONProvider(app)

# Every POST request must carry the CSRF token of the session: forms in a hidden field, and fetch()
# calls in the X-CSRFToken header. Students keep problem pages open for hours, so the token lasts
# as long as the session instead of expiring after one hour
app.config.setdefault('WTF_CSRF_TIME_LIMIT', None)
csrf = CSRFProtect(app)
# The database object maps Python objects to DB's tuples (ORM, object-relational mapping). The
# tables are created and updated by the migrations of the migrations/ folder, which make database
# applies once before starting the servers: the gunicorn workers import this module at the same
# time, and changing the same tables in parallel fails in all of them but one. PostgreSQL alters
# tables in place, so migrations do not need the batch mode of SQLite (copy and move each table)
db.init_app(app)
Migrate(app, db, directory=os.path.join(app_path, 'migrations'), render_as_batch=False)
# The events of the activity log are also counted in the database, for the pages of the users
add_listener(count_event)

@app.before_request
def check_session():
    """ Log out users that an administrator suspended or deleted after they logged in """
    refresh_session()

def log_visit():
    """ Log the visit to a page of data tables, unless a script of the page asked for it (fetch()
    sends Sec-Fetch-Dest: empty), such as a search while the user types, which is not a visit """
    if flask.request.headers.get('Sec-Fetch-Dest') != 'empty':
        log_event('visit')

def log_course_visit(course: str, material: str, kind: str):
    """ Log the visit to a page of a course: the course itself, or a problem or page of it (the
    material of the given name and kind), with the code of the section of the logged user in it,
    empty if they may not enter it (the page answers 404) """
    log_event('visit', course=course, section_code=CourseController.section_code_of(course),
        material=material, type=kind)

# Courses -----------------------------------------------------------------------------------------

@app.route('/')
def get_index():
    """ Homepage: list of my courses and available courses """
    # The return value of a view function is the response to the client
    log_event('visit')
    return CourseController.get_index()

@app.route('/course/<name>')
def get_course(name):
    """ Get the contents of the course identified by name """
    require_login()
    # The return value of a view function is the response to the client
    log_course_visit(name, name, 'course')
    return CourseController.get_course(name)

@app.route('/course/<name>/section/new', methods=['GET', 'POST'])
def offer_course(name):
    """ The professor of a prepared course offers it in a new section """
    require_login()
    return SectionController.create(name)

@app.route('/section/<int:section_id>', methods=['GET', 'POST'])
def get_section(section_id):
    """ The professor of a section sees the progress of its students, and edits it """
    require_login()
    return SectionController.show(section_id)

@app.route('/section/units')
def find_units():
    """ The form of a section asks for the academic units of an institution """
    return UnitSearchController.find_units()

@app.route('/section/<int:section_id>/assessment', methods=['POST'])
def apply_assessment(section_id):
    """ The professor of a section changes its assessment scheme and its nested schemes """
    return SectionController.apply_assessment(section_id)

@app.route('/section/<int:section_id>/assessment/use', methods=['POST'])
def use_assessment_scheme(section_id):
    """ The professor of a section makes it use another assessment scheme with a name """
    return SectionController.use_scheme(section_id)

@app.route('/section/<int:section_id>/assessment/name')
def check_scheme_name(section_id):
    """ The form of the assessment of a section asks whether a name of a scheme is free """
    return SectionController.check_scheme_name(section_id)

@app.route('/section/<int:section_id>/update', methods=['POST'])
def update_section(section_id):
    """ The professor of a section makes it show the last version of its course """
    return SectionController.update(section_id)

@app.route('/section/<int:section_id>/delete')
def get_section_removal(section_id):
    """ The professor of a section, or who manages the units that offer it, asks to delete it """
    require_login()
    return SectionRemovalController.show(section_id)

@app.route('/section/<int:section_id>/delete', methods=['POST'])
def delete_section(section_id):
    """ The professor of a section, or who manages the units that offer it, deletes it """
    return SectionRemovalController.delete(section_id)

@app.route('/section/<int:section_id>/archive', methods=['POST'])
def archive_section(section_id):
    """ The professor of a section, or who manages the units that offer it, archives it """
    return SectionRemovalController.archive(section_id)

@app.route('/section/<int:section_id>/assistant', methods=['POST'])
def add_section_assistant(section_id):
    """ The professor of a section adds an assistant to it """
    return AssistantController.add(section_id)

@app.route('/section/<int:section_id>/assistant/<int:assistant_id>/remove', methods=['POST'])
def remove_section_assistant(section_id, assistant_id):
    """ The professor of a section removes an assistant from it """
    return AssistantController.remove(section_id, assistant_id)

@app.route('/section/<int:section_id>/students', methods=['POST'])
def add_section_students(section_id):
    """ The professor of a section enrolls or invites the students of a list """
    return RosterController.add(section_id)

@app.route('/section/<int:section_id>/signatures')
def get_signature_sheet(section_id):
    """ The professor of a section opens a sheet to print it, where its students sign """
    require_login()
    return RosterController.show_signatures(section_id)

@app.route('/section/<int:section_id>/invitation/<int:invitation_id>/withdraw', methods=['POST'])
def withdraw_invitation(section_id, invitation_id):
    """ The professor of a section withdraws a pending invitation to it """
    return RosterController.withdraw_invitation(section_id, invitation_id)

@app.route('/section/<int:section_id>/deadline', methods=['POST'])
def save_section_deadline(section_id):
    """ The professor of a section changed the deadline of a material in the course page """
    return DeadlineController.save(section_id)

@app.route('/section/<int:section_id>/enroll', methods=['POST'])
def enroll_section(section_id):
    """ The logged user enrolls in an open section """
    return SectionController.enroll(section_id)

@app.route('/section/<int:section_id>/leave', methods=['POST'])
def leave_section(section_id):
    """ The logged user withdraws from a section where they enrolled by themselves """
    return SectionChoiceController.leave(section_id)

@app.route('/section/<int:section_id>/enter', methods=['POST'])
def enter_section(section_id):
    """ The logged user chooses which one of the two sections that they take at once they see """
    return SectionChoiceController.enter(section_id)

# Review of the students of a section --------------------------------------------------------------

# The problem page of a review asks for the same paths as the one of a problem, after its own
REVIEW_URL = '/section/<int:section_id>/student/<int:user_id>'

@app.route(f'{REVIEW_URL}/withdraw', methods=['POST'])
def withdraw_student(section_id, user_id):
    """ The professor of a section withdraws a student from it """
    return RosterController.withdraw(section_id, user_id)

@app.route(f'{REVIEW_URL}/deadline', methods=['POST'])
def save_student_deadline(section_id, user_id):
    """ The professor of a section extended the deadline of a material for a student """
    return DeadlineController.save_student(section_id, user_id)

@app.route(f'{REVIEW_URL}/problem/<name>')
def get_review_problem(section_id, user_id, name):
    """ The professor of a section sees the solution of a student to a problem """
    require_login()
    return ReviewController.get_problem(section_id, user_id, name)

@app.route(f'{REVIEW_URL}/problem/<name>', methods=['POST'])
def post_review_problem(section_id, user_id, name):
    """ The problem page of a review asked for an action: fetch the problem, or run code, which
    saves nothing """
    return ReviewController.post_problem(section_id, user_id, name)

@app.route(f'{REVIEW_URL}/problem/<name>/versions')
def get_review_versions(section_id, user_id, name):
    """ The problem page of a review asked for the versions of the solution of the student """
    return ReviewController.get_versions(section_id, user_id, name)

@app.route(f'{REVIEW_URL}/problem/<name>/versions/<commit>')
def get_review_version(section_id, user_id, name, commit):
    """ The problem page of a review asked for the code of a version of the solution """
    return ReviewController.get_version(section_id, user_id, name, commit)

@app.route(f'{REVIEW_URL}/problem/<name>/tests')
def get_review_tests(section_id, user_id, name):
    """ The problem page of a review asked for the test cases that the student wrote """
    return ReviewController.get_tests(section_id, user_id, name)

@app.route(f'{REVIEW_URL}/page/<name>')
def get_review_page(section_id, user_id, name):
    """ The professor of a section sees the answers of a student in a page, read only """
    require_login()
    return ReviewController.get_page(section_id, user_id, name)

@app.route(REVIEW_URL)
def get_section_student(section_id, user_id):
    """ The professor of a section sees the page of a student, with their grades, the assessments
    of their concepts, and their profile """
    require_login()
    return SectionStudentController.show(section_id, user_id)

@app.route(f'{REVIEW_URL}/concept/<concept>', methods=['POST'])
def save_concept_assessment(section_id, user_id, concept):
    """ The page of a student saved a change of the assessment of a concept """
    return SectionStudentController.save(section_id, user_id, concept)

@app.route(f'{REVIEW_URL}/task/<int:component_id>/<int:number>', methods=['POST'])
def save_task_grade(section_id, user_id, component_id, number):
    """ The page of a student saved a change of the grade of a task of a component of tasks """
    return SectionStudentController.save_task(section_id, user_id, component_id, number)

@app.route(f'{REVIEW_URL}/concept/<concept>/new', methods=['POST'])
def open_concept_assessment(section_id, user_id, concept):
    """ The professor of a section opens a new assessment of a concept of a student """
    return SectionStudentController.open_new(section_id, user_id, concept)

@app.route(f'{REVIEW_URL}/concept/<concept>/requisites')
def get_requisite_assessments(section_id, user_id, concept):
    """ The side panel of the page of a student asked how they did in a concept in the courses that
    the one of the section requires """
    return SectionStudentController.show_requisites(section_id, user_id, concept)

@app.route('/section/<int:section_id>/scale')
def get_assessment_scale(section_id):
    """ The side panel of the page of a student asked how to assess the concepts of the students of
    the section: the rubric of the concepts, and when an assessment closes """
    return SectionStudentController.show_scale(section_id)

@app.route('/course/<course_name>/files/<path:filename>')
@talisman(content_security_policy=FILE_CSP)
def get_course_file(course_name, filename):
    """ Browser asked for an image of the course, e.g. its picture or banner """
    return ProblemController.get_course_file(course_name, filename)

# Problems ----------------------------------------------------------------------------------------

@app.route('/problem/<course>/<problem>')
def get_problem(course, problem):
    """ User asked for the problem page """
    require_login()
    log_course_visit(course, problem, 'problem')
    return ProblemController.get_problem(course, problem)

@app.route('/problem/<course_name>/<problem_name>/info')
def get_problem_info(course_name, problem_name):
    """ The side panel asked for the information of a problem: its authors, test cases... """
    return ProblemInfoController.get_info(course_name, problem_name)

@app.route('/problem/<course_name>/<problem_name>/files/<path:filename>')
@talisman(content_security_policy=FILE_CSP)
def get_problem_file(course_name, problem_name, filename):
    """ Browser asked for an image of the problem statement """
    return ProblemController.get_file(course_name, problem_name, filename)

@app.route('/problem/<course_name>/<problem_name>', methods=['POST'])
def post_problem(course_name, problem_name):
    """ Client JavaScript asked for an action: fetch problem, run code, save code... """
    return ProblemController.post_problem(course_name, problem_name)

@app.route('/problem/<course_name>/<problem_name>/versions')
def get_versions(course_name, problem_name):
    """ Client JavaScript asked for the versions of the solution of the user, for its slider """
    return ProblemController.get_versions(course_name, problem_name)

@app.route('/problem/<course_name>/<problem_name>/versions/<commit>')
def get_version(course_name, problem_name, commit):
    """ Client JavaScript asked for the code of a version of the solution of the user """
    return ProblemController.get_version(course_name, problem_name, commit)

@app.route('/problem/<course_name>/<problem_name>/tests')
def get_tests(course_name, problem_name):
    """ Client JavaScript asked for the test cases that the user wrote for the problem """
    return user_tests(course_name, problem_name)

# Pages of courses --------------------------------------------------------------------------------

@app.route('/page/<course>/<page>')
def get_page(course, page):
    """ User asked for a page of a course, e.g. a lesson """
    require_login()
    log_course_visit(course, page, 'page')
    return PageController.get_page(course, page)

@app.route('/page/<course_name>/<page_name>/info')
def get_page_info(course_name, page_name):
    """ The side panel asked for the information of a page: its concepts, points... """
    return PageInfoController.get_info(course_name, page_name)

@app.route('/page/<course_name>/<page_name>/files/<path:filename>')
@talisman(content_security_policy=FILE_CSP)
def get_page_file(course_name, page_name, filename):
    """ Browser asked for an image, video, audio, or subtitles of a page """
    return PageController.get_file(course_name, page_name, filename)

@app.route('/page/<course_name>/<page_name>/answer', methods=['POST'])
def post_answer(course_name, page_name):
    """ User answered a question of a page (logged as an answer event) """
    return PageController.post_answer(course_name, page_name)


# Users -------------------------------------------------------------------------------------------

@app.route('/user', methods=['GET', 'POST'])
def user():
    """ Get/post the login or preferences dialog. Opening the page is a visit; sending its form is
    logged as what it does (a login, a failed login, the preferences) """
    if flask.request.method == 'GET':
        log_event('visit')
    return UserForm.show_form(SsoProvider.listed(), ResumeController.tab, accept_invitations)

@app.route('/user/<int:user_id>')
def get_user_page(user_id):
    """ User asked for the page of a user, theirs or the one of somebody else """
    return UserPageController.show(user_id)

@app.route('/user/<int:user_id>/resume')
def get_shared_resume(user_id):
    """ User asked for the résumé that a user shares with them """
    return ResumeController.show_shared(user_id)

@app.route('/user/resume')
def get_resume():
    """ User reads their résumé, e.g. to print it """
    log_event('visit')
    return ResumeController.show()

@app.route('/user/resume', methods=['POST'])
def save_resume():
    """ User sent the form of their résumé, and with whom they share it """
    return ResumeController.save()

@app.route('/user/resume/link', methods=['POST'])
def change_resume_link():
    """ User makes, changes, or disables the public link of their résumé """
    return ResumeController.change_link()

@app.route('/resume/<public_guid>')
def get_public_resume(public_guid):
    """ Anyone with the public link of a résumé reads it, without a session """
    return ResumeController.show_public(public_guid)

@app.route('/resume/<public_guid>/photo.avif')
def get_public_photo(public_guid):
    """ Browser asked for the photo of a public résumé """
    return ResumeController.get_public_photo(public_guid)

@app.route('/user/avatar/<avatar_guid>/<size>.avif')
def get_avatar(avatar_guid, size):
    """ Browser asked for the avatar of a user, large or small. Only logged users get it """
    return User.get_avatar(avatar_guid, size)

@app.route('/unit/logo/<logo_guid>.avif')
def get_unit_logo(logo_guid):
    """ Browser asked for the logo of an academic unit that somebody sent. Only logged users get
    it """
    return send_logo(logo_guid)

@app.route('/user/session/<int:session_id>/end', methods=['POST'])
def end_user_session(session_id):
    """ User ends another session of theirs, e.g. one forgotten open in a computer lab """
    return SessionController.end(session_id)

@app.route('/user/session/end-others', methods=['POST'])
def end_other_user_sessions():
    """ User ends every session of theirs but this one """
    return SessionController.end_others()

@app.route('/user/session/active', methods=['POST'])
def user_session_activity():
    """ A page tells that the user is active in it, so the session does not end """
    return SessionController.active()

@app.route('/user/repo')
def get_repo():
    """ Client JavaScript asked for the state of the student repo of the user and its jobs """
    return RepoController.get_state()

@app.route('/user/repo/origin', methods=['POST'])
def set_repo_origin():
    """ User set the URL of the remote of their student repo """
    return RepoController.set_origin()

@app.route('/user/repo/professor', methods=['POST'])
def add_professor_repo():
    """ A professor adds a repo with courses, and the judge clones it in the background """
    return RepoController.add_professor_repo()

@app.route('/user/repo/professor/<int:repo_id>', methods=['POST'])
def pull_professor_repo(repo_id):
    """ A professor changes the URL of their repo, if needed, and the judge clones or pulls it in
    the background """
    return RepoController.pull_professor_repo(repo_id)

@app.route('/user/repo/<kind>', methods=['POST'])
def start_repo_job(kind):
    """ User asked for a zip of their student repo (solutions or history), or to push it """
    return RepoController.start_job(kind)

@app.route('/user/repo/<kind>.zip')
def get_repo_zip(kind):
    """ User downloads the zip that a job of their student repo made """
    return RepoController.download(kind)

@app.route('/logout', methods=['POST'])
def logout():
    """ User wants to logout. Only POST with the CSRF token, so other sites cannot log users out """
    return log_out()

@app.route('/login/sso/<alias>')
def sso_login(alias):
    """ User chose to log in with a single sign-on provider: go to its login page """
    return SsoController.start(alias)

@app.route('/login/sso/<alias>/callback')
def sso_callback(alias):
    """ The single sign-on provider sent the user back after logging in """
    return SsoController.callback(alias)

# Administration ----------------------------------------------------------------------------------

@app.route('/admin/users')
def get_users_admin():
    """ Administrator asked for the page of users: login methods and the list of users """
    log_visit()
    return UserAdminController.get_users()

@app.route('/admin/users/import', methods=['POST'])
def import_users():
    """ Administrator sends a CSV or TSV file with users to add """
    return UserAdminController.import_users()

@app.route('/admin/users/<int:user_id>', methods=['GET', 'POST'])
def edit_user(user_id):
    """ Administrator asked for the form of a user, or sent it """
    return UserAdminController.edit_user(user_id)

@app.route('/admin/users/<int:user_id>/suspend', methods=['POST'])
def suspend_user(user_id):
    """ Administrator suspends a user, who cannot log in until activated again """
    return UserAdminController.set_status(user_id, 'suspended')

@app.route('/admin/users/<int:user_id>/activate', methods=['POST'])
def activate_user(user_id):
    """ Administrator activates a suspended user again """
    return UserAdminController.set_status(user_id, 'active')

@app.route('/admin/users/<int:user_id>/delete', methods=['POST'])
def delete_user(user_id):
    """ Administrator removes a user and their data, but not their activity in the log """
    return UserAdminController.delete_user(user_id)

@app.route('/admin/institutions')
def get_institutions():
    """ Administrator, or the head of a unit, asked for the list of institutions """
    log_visit()
    return UnitController.get_institutions()

@app.route('/admin/institutions/new', methods=['GET', 'POST'])
def add_institution():
    """ Administrator asked for the form of a new institution, or sent it """
    return UnitController.add_unit()

@app.route('/admin/institutions/import', methods=['POST'])
def import_institutions():
    """ Administrator sent a file with institutions and their units, or confirmed it """
    return ImportController.import_units()

@app.route('/admin/institutions/<int:unit_id>/import', methods=['POST'])
def import_units(unit_id):
    """ Administrator sent a file with the units of an institution, or confirmed it """
    return ImportController.import_units(unit_id)

@app.route('/admin/institutions/<int:unit_id>')
def get_institution(unit_id):
    """ Administrator, or the head of a unit, asked for the units of an institution """
    log_visit()
    return UnitController.get_institution(unit_id)

@app.route('/admin/institutions/<int:unit_id>/calendar', methods=['POST'])
def save_calendar(unit_id):
    """ Administrator sent the form of the calendar of an institution, or confirmed it """
    return CalendarController.save(unit_id)

@app.route('/admin/units/heads')
def find_heads():
    """ The form of an academic unit asked for the users that may head it """
    return HeadController.find_heads()

@app.route('/admin/units/<int:unit_id>', methods=['GET', 'POST'])
def edit_unit(unit_id):
    """ Administrator, or the head of a unit that contains it, asked for the page of an academic
    unit, or sent its form. The head of the unit asked for its degrees """
    return UnitController.edit_unit(unit_id)

@app.route('/admin/units/<int:unit_id>/new', methods=['GET', 'POST'])
def add_unit(unit_id):
    """ Administrator, or the head of the given unit or of one that contains it, asked for the form
    of a new unit inside it, or sent it """
    return UnitController.add_unit(unit_id)

@app.route('/admin/units/<int:unit_id>/sections')
def get_unit_sections(unit_id):
    """ Administrator, or the head of the given unit or of one that contains it, asked for the
    sections that it offers """
    log_visit()
    return UnitSectionController.show(unit_id)

@app.route('/admin/units/<int:unit_id>/delete', methods=['POST'])
def delete_unit(unit_id):
    """ Administrator, or the head of a unit that contains it, removes an academic unit """
    return UnitController.delete_unit(unit_id)

@app.route('/admin/units/<int:unit_id>/degrees/new', methods=['POST'])
def add_degree(unit_id):
    """ Administrator, or the head of the given unit or of one that contains it, adds a degree to
    it """
    return DegreeController.add_degree(unit_id)

@app.route('/admin/degrees/<int:degree_id>', methods=['POST'])
def edit_degree(degree_id):
    """ Administrator, or the head of its unit or of one that contains it, changes a degree """
    return DegreeController.edit_degree(degree_id)

@app.route('/admin/degrees/<int:degree_id>/delete', methods=['POST'])
def delete_degree(degree_id):
    """ Administrator, or the head of its unit or of one that contains it, deletes a degree """
    return DegreeController.delete_degree(degree_id)

@app.route('/admin/degrees/<int:degree_id>/plans/new', methods=['POST'])
def add_plan(degree_id):
    """ Administrator, or the head of its unit or of one that contains it, adds a study plan to a
    degree """
    return DegreeController.add_plan(degree_id)

@app.route('/admin/plans/<int:plan_id>', methods=['POST'])
def edit_plan(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, changes a study plan """
    return DegreeController.edit_plan(plan_id)

@app.route('/admin/plans/<int:plan_id>/copy', methods=['POST'])
def copy_plan(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, adds a study plan with
    the courses of another one """
    return DegreeController.copy_plan(plan_id)

@app.route('/admin/plans/<int:plan_id>/import', methods=['POST'])
def import_plan(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, sent a file with the
    courses of a study plan, or confirmed it """
    return PlanImportController.import_courses(plan_id)

@app.route('/admin/plans/<int:plan_id>/delete', methods=['POST'])
def delete_plan(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, deletes a study plan """
    return DegreeController.delete_plan(plan_id)

@app.route('/admin/units/<int:unit_id>/courses')
def find_plan_courses(unit_id):
    """ The form of a course of a study plan asked for the courses of the institution that have the
    text that the user writes """
    return CurriculumController.find_courses(unit_id)

@app.route('/admin/units/<int:unit_id>/teaching-units')
def find_teaching_units(unit_id):
    """ The form of a course of a study plan asked for the units that may teach it """
    return CurriculumController.find_units(unit_id)

@app.route('/admin/plans/<int:plan_id>/courses/new', methods=['POST'])
def add_plan_course(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, adds a course to a study
    plan """
    return CurriculumController.add_course(plan_id)

@app.route('/admin/plan-courses/<int:item_id>', methods=['POST'])
def edit_plan_course(item_id):
    """ Administrator, or the head of its unit or of one that contains it, changes a course of a
    study plan """
    return CurriculumController.edit_course(item_id)

@app.route('/admin/plan-courses/<int:item_id>/move', methods=['POST'])
def move_plan_course(item_id):
    """ Administrator, or the head of its unit or of one that contains it, moves a course of a study
    plan to another place """
    return CurriculumController.move_course(item_id)

@app.route('/admin/plan-courses/<int:item_id>/delete', methods=['POST'])
def delete_plan_course(item_id):
    """ Administrator, or the head of its unit or of one that contains it, deletes a course from a
    study plan """
    return CurriculumController.delete_course(item_id)

@app.route('/admin/plans/<int:plan_id>/emphases/new', methods=['POST'])
def add_plan_emphasis(plan_id):
    """ Administrator, or the head of its unit or of one that contains it, adds an emphasis to a
    study plan """
    return EmphasisController.add_emphasis(plan_id)

@app.route('/admin/plan-emphases/<int:emphasis_id>', methods=['POST'])
def edit_plan_emphasis(emphasis_id):
    """ Administrator, or the head of its unit or of one that contains it, changes the name of an
    emphasis of a study plan """
    return EmphasisController.edit_emphasis(emphasis_id)

@app.route('/admin/plan-emphases/<int:emphasis_id>/delete', methods=['POST'])
def delete_plan_emphasis(emphasis_id):
    """ Administrator, or the head of its unit or of one that contains it, deletes an emphasis of a
    study plan, with the courses that are only in it """
    return EmphasisController.delete_emphasis(emphasis_id)

@app.route('/admin/sso/new', methods=['GET', 'POST'])
def add_sso_provider():
    """ Administrator asked for the form of a new single sign-on provider, or sent it """
    return SsoAdminController.edit_provider()

@app.route('/admin/sso/<alias>', methods=['GET', 'POST'])
def edit_sso_provider(alias):
    """ Administrator asked for the form of a single sign-on provider, or sent it """
    return SsoAdminController.edit_provider(alias)

@app.route('/admin/sso/<alias>/delete', methods=['POST'])
def delete_sso_provider(alias):
    """ Administrator removes a single sign-on provider """
    return SsoAdminController.delete_provider(alias)

@app.route('/admin/log')
def get_log():
    """ Administrator asked for the activity log and its analysis tables, as a zip file """
    return LogController.download('log', CourseController.load_all_courses)

@app.route('/admin/submissions')
def get_submissions():
    """ Administrator asked for the code of the runs, a folder per submission, as a zip file """
    return LogController.download('submissions', CourseController.load_all_courses)

@app.route('/admin/reports')
def get_reports():
    """ Administrator asked for the reports: the check of the backends and the disk """
    log_visit()
    return ReportController.show()

# Misc --------------------------------------------------------------------------------------------

@app.route('/status', methods=['GET'])
def get_status():
    """ Client JS asked for backend status, propagate it """
    # TODO(jhc): summarize status of all available backends
    status = Backends.ask_status(app.config['BACKENDS'][0])
    if status is None:
        return flask.jsonify({ 'status': 'offline', 'error': 'backend not available' }), 504
    return status

@app.route('/translations/<language>.json')
def get_translations(language):
    """ Client JavaScript asked for the translations of its texts to the language of the page """
    return flask.jsonify(client_translations(language))

@app.route('/help')
def get_help():
    """ Used in experiment to provide reference about the concepts to solve the tasks """
    log_event('visit')
    return flask.render_template('help.html', it={ })


# Errors ------------------------------------------------------------------------------------------

@app.errorhandler(404)
def get_not_found(_): # error
    ''' Get the not found page for a 404 error '''
    return flask.render_template('not_found.html', it={ }), 404

@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    """ A POST request came without a valid CSRF token: forged by another site, or the session
    expired. JavaScript clients get a JSON error, and form users go back with a message """
    app.logger.warning('CSRF rejected %s %s: %s', flask.request.method, flask.request.path,
        error.description)
    message = gettext('Your session expired or the request was not valid. Reload the page and '
        'try again.')
    if flask.request.is_json:
        return flask.jsonify({ 'error': message }), 400
    flask.flash(message, 'error')
    # All the forms of the site are in the user page (login, preferences, and logout)
    return flask.redirect(flask.url_for('user'))

# Headers ------------------------------------------------------------------------------------------

@app.after_request
def set_headers(response):
    """ Set other security policy headers that Talisman does not set. Talisman sets its headers
    after this function, so the ones it sets (e.g. Referrer-Policy) are configured in Talisman """
    # Avoid other websites to embed our resources
    response.headers['Cross-Origin-Resource-Policy'] = 'same-site'
    # Load resources of other sites without credentials (cookies), unless they allow them with
    # CORS, so the files of CDNs that do not send Cross-Origin-Resource-Policy still load
    response.headers['Cross-Origin-Embedder-Policy'] = 'credentialless'
    # Avoid an attacker open our site in a new window
    response.headers['Cross-Origin-Opener-Policy'] = 'same-origin'
    # The session ended (end_session() of users.py): the browser deletes the data that the pages
    # of the user keep in it, so the next user of the browser never gets it
    if flask.g.get('clear_site_data'):
        response.headers['Clear-Site-Data'] = '"storage"'
    return response
