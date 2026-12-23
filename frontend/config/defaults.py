# Default configuration of the frontend. The frontend loads this file, and then config/config.py
# (git-ignored), which only needs the settings of each server that differ from these: at least
# SECRET_KEY, and usually DATA_FOLDER and BACKENDS. A setting in config.py replaces the whole value
# of this file, e.g. a dictionary of defaults per language is not merged. Keep this file complete
# and valid: the code reads every setting from it without fallback values

# Data folder to store course repos, student code submissions
DATA_FOLDER = "/home/user/vygdata"
# Free bytes of the disk of DATA_FOLDER that the frontend keeps for its databases and logs. Below
# them, runs are judged, but their code is neither committed to the student repo nor appended to
# the code file of the activity log, and the zips of the student repos and the clones and pulls of
# the professor repos do not start; the zips older than REPO_ZIP_RETENTION are deleted first. The
# home page and the users page warn the administrators
DATA_FOLDER_MIN_FREE = 1024 * 1024 * 1024
# Name of the student repo: the bare git repo with the solutions to the questions and problems that
# each user submits as a student, in their folder DATA_FOLDER/user/<username>
STUDENT_REPO_NAME = "student_repo"
# Bytes of a student repo, measured after each run that commits to it. A run of a repo that reached
# them is judged, but its code and the test cases of the user are not committed. From
# STUDENT_REPO_WARNING_PERCENT of them, the problem pages and the Repositories section warn the
# user, and the home page and the users page warn the administrators, who may raise this limit if
# students make good use of the judge, or suspend the users who attack it
STUDENT_REPO_MAX_SIZE = 100 * 1024 * 1024
STUDENT_REPO_WARNING_PERCENT = 90
# Loose objects of a student repo (about 8 per run) that make git pack them, after the answer of a
# run that committed, with the lowest priority of the OS: gc.auto of git, whose default is 6700,
# about 800 runs, and the ones of a repo beyond STUDENT_REPO_WARNING_PERCENT, packed more often to
# save the space that it has left
STUDENT_REPO_GC_OBJECTS = 6700
STUDENT_REPO_FULL_GC_OBJECTS = 670
# Background jobs on the student repos (Repositories section of the home page): zip the last
# solutions, zip a copy of the repo with its history, and push it to the remote of the user. They
# run with the lowest priority of the OS. Seconds that a job may take, jobs that the server runs at
# once (a user runs one of each kind at a time), and seconds that the zips are kept for download.
# The commits of the runs bound the student repos (STUDENT_REPO_MAX_SIZE), so a full repo can still
# be zipped and pushed
REPO_JOB_TIMEOUT = 300
REPO_MAX_JOBS = 4
REPO_ZIP_RETENTION = 24 * 60 * 60
# Professor repos with courses (Repositories section of the home page, only for professors), which
# background jobs clone into DATA_FOLDER/user/<username>/<repo> and pull from the main branch.
# Seconds that a clone may take (repos of courses may have many materials) and that a pull may
# take, and bytes of a clone: a bigger clone is removed, and a pull that makes it bigger is undone
PROFESSOR_REPO_CLONE_TIMEOUT = 15 * 60
PROFESSOR_REPO_PULL_TIMEOUT = 5 * 60
PROFESSOR_REPO_MAX_SIZE = 1024 * 1024 * 1024
# Hosts where users may push their student repos and clone their professor repos, over SSH only
# (e.g. git@github.com:user/repo.git). Other hosts are refused, so users cannot make the server
# connect to other computers
REPO_ORIGIN_HOSTS = ['github.com', 'gitlab.com', 'ssh.bitbucket.org', 'git.ucr.ac.cr']
# Only for development, forbidden in production: folders of this computer (absolute paths, e.g.
# ['/home/user/dev']) where professors may have the working copies of their repos, so a professor
# repo may have the path of one as URL, and its pulls bring its working tree, also the changes that
# are not committed yet. They are used only while the frontend runs with FLASK_DEBUG (make in
# development), and then the frontend does not start if one of them does not exist; without it,
# the start reports this setting as an error, and paths are not valid URLs. Empty, no professor
# repo is a local folder
REPO_LOCAL_ORIGINS = []
# Dates of the sections of courses, which turn the weeks when their contents open and close (start
# and finish of the configuration file of the course) into dates. The time zone of those dates, e.g.
# 'America/Costa_Rica' (a name of the tz database, which the server must have): contents open at
# 00:00 and close at 23:59 there. Empty is the time zone of the server
TIME_ZONE = ''
# The weekday when weeks start: 'monday', ..., 'saturday', or 'sunday'. With 'sunday', the contents
# of a week close on Saturday
FIRST_WEEKDAY = 'sunday'
# Whether the sections have no lessons in Holy Week, the week of the Good Friday (Easter of the
# Gregorian calendar), so their dates skip it, as if that week did not exist
SKIP_HOLY_WEEK = False
# Currencies of the cost of the sections of courses, as ISO 4217 codes, the first one by default.
# Payments are not implemented yet
SECTION_CURRENCIES = ['USD', 'CRC', 'EUR']
# Database URI for SQLAlchemy. Without user and password, PostgreSQL uses the system user
SQLALCHEMY_DATABASE_URI = 'postgresql+psycopg:///vygoj'
# Frontend network port to listen on
PORT = 8080
# Backend server URIs, at least one. A random one will be selected for each code run request
BACKENDS = [ "http://localhost:9090" ]
# Addresses of the language servers (langserv/, see its readme.adoc), where the code editor of the
# problem page connects to get suggestions and parameter hints, as browsers reach them, e.g.
# 'ws://localhost:7070', or 'wss://vygoj.ucr.ac.cr/langserv/1/' through the reverse proxy of the
# frontend, which lets them have private addresses. Each user always gets the same one (a hash of
# their email chooses it), so the limit of editors per user of each server holds. The default is
# the one of make in the root folder. Empty disables them, and the editor only suggests the words
# of the code
LANG_SERVERS = ['ws://localhost:7070']
# Secret shared with the language servers, as LANG_SERVER_SECRET in langserv/config/config.py, to
# sign the keys that let the users who may open a problem connect to them. Anyone who knows it can
# use the language servers, so with LANG_SERVERS the frontend refuses to start without it or with
# fewer than 32 characters. make config adds a random one to config.py, the same of the language
# server if it is in this computer
LANG_SERVER_SECRET = ''
# Limits of the code runs. Each one has an absolute range [ABS_MIN_*, ABS_MAX_*] for this judge, and
# a default DEF_* used when a problem does not choose a value. Professors may choose values in the
# range in vygoj.json (min_duration, max_duration, max_total_duration, max_output_size); values out
# of the range are clamped. Defaults may be a number, or a dictionary with a number for each
# language (a language without entry gets the absolute bound). The backend receives the effective
# values
# Wall time in seconds of each test case (min_duration and max_duration of problems and test cases).
# Interpreted and JVM languages start slower than compiled ones. A min_duration of 0 means no
# minimum. The wall time is measured in hundredths of a second, so use minimums of tenths
ABS_MIN_RUN_DURATION = 0
ABS_MAX_RUN_DURATION = 10
DEF_MIN_RUN_DURATION = 0
DEF_MAX_RUN_DURATION = {
    'C': 2, 'C++': 2,
    'Java': 4,
    'Alecci': 6, 'Python': 6,
}
# Seconds of a whole submission: compiling and running all its test cases one after the other
# (max_total_duration), the ones of the problem and then the ones of the student. Test cases that do
# not fit are not run. Students wait for the answer up to the max_total_duration of the problem plus
# 55 seconds at most, and 15 more for each other backend in BACKENDS, and a slot of a backend is
# busy meanwhile. DEF_MAX_TOTAL_DURATION must be greater than 0
ABS_MIN_TOTAL_DURATION = 0
ABS_MAX_TOTAL_DURATION = 60
DEF_MAX_TOTAL_DURATION = 30
# Bytes of the standard output and error of each visible test case, and of the compiler output,
# shown to students (max_output_size). Longer outputs end with "(truncated)", and the ones that
# differ from the expected ones far from their start are shown around the difference. Outputs are
# compared complete, and the output of hidden test cases is never sent. The backends send up to the
# MAX_SHOWN_OUTPUT_SIZE of their config.py (16 KiB by default). Problems with many visible test
# cases show less of each output, so their results fit in MAX_RESULT_SIZE
ABS_MIN_OUTPUT_SIZE = 0
ABS_MAX_OUTPUT_SIZE = 16 * 1024
DEF_MAX_OUTPUT_SIZE = 16 * 1024
# Runs of each user, so a user or a robot cannot take the backends: one run at a time,
# MIN_RUN_INTERVAL seconds between the starts of two runs, and MAX_RUNS_PER_HOUR runs in an hour.
# A student who runs the code every 30 seconds while fixing it stays below them
MIN_RUN_INTERVAL = 5
MAX_RUNS_PER_HOUR = 120
# Fair share of the backends. Each backend judges some runs at the same time (RUNS in its
# Makefile), the capacity of the judge together. While the runs in progress take FAIR_SHARE_LOAD
# percent of the capacity or more, a user whose runs of the last FAIR_SHARE_WINDOW seconds took
# more than their share waits: the capacity times the window, divided by the users who ran code in
# the window, e.g. 8 runs * 600 s / 40 students = 120 seconds of backend each. Users within their
# share always have the rest of the capacity, and nobody waits while the judge is not busy. 0
# applies the share always, and 100 never. A run that finds the whole capacity busy always waits
FAIR_SHARE_WINDOW = 10 * 60
FAIR_SHARE_LOAD = 50
# Sizes of problems, solutions, and results, in bytes of UTF-8. Larger ones would take the memory
# of the servers, the network, and the disks of the repos and the logs. The backends accept up to
# the values of their config.py, which have the same names: a backend with a smaller one rejects
# some runs, so larger ones need them changed there too (the frontend reports the differences when
# it starts, see /admin/reports). Each one must be an integer greater than 0
# Test cases of a problem: how many, and their files together (arguments, input, and expected
# output and error). A problem with more cannot run, and its professor sees a warning. A test case
# larger than TEST_SIZE_WARNING only gets a warning: smaller ones make faster runs and pages
MAX_PROBLEM_TESTS = 64
MAX_PROBLEM_SIZE = 16 * 1024 * 1024
TEST_SIZE_WARNING = 1024 * 1024
# Statement of a problem, a file that is not loaded if it is larger (also the file of a page), and
# its initial code: the problem cannot run if its initial code is larger together, or larger than
# MAX_SOLUTION_FILE_SIZE in a language
MAX_STATEMENT_SIZE = 1024 * 1024
MAX_INITIAL_CODE_SIZE = 1024 * 1024
# The problem page shows the files of the test cases that are not hidden up to MAX_EXCERPT_SIZE
# each, and MAX_PAGE_TESTS_SIZE together. Longer files end with "(end of excerpt)"
MAX_EXCERPT_SIZE = 16 * 1024
MAX_PAGE_TESTS_SIZE = 1024 * 1024
# Solutions of students: how many files, the size of each file, which also bounds each argument,
# input, and expected output and error of their test cases and the input of a run, the size of a
# solution with its test cases, and how many test cases they add to the ones of the problem
MAX_SOLUTION_FILES = 32
MAX_SOLUTION_FILE_SIZE = 16 * 1024
MAX_SOLUTION_SIZE = 1024 * 1024
MAX_SOLUTION_TESTS = 32
# Outputs of a result together, which the backend sends and the browser shows (see max_output_size)
MAX_RESULT_SIZE = 1024 * 1024
# Bytes of memory of the materials that each gunicorn worker keeps loaded: problems, with their
# statements, initial codes, and test cases (each one about MAX_PROBLEM_SIZE at most), and pages
# (each one MAX_STATEMENT_SIZE at most). The least recently used ones are dropped first, and loaded
# again from their folders when they are used. It must be an integer greater than 0; a value
# smaller than a material makes every request load it again
MAX_LOADED_MATERIALS_SIZE = 256 * 1024 * 1024
# Bytes of each image, video, audio, or subtitles file of a course repo that browsers may get (e.g.
# the images of statements). Each request reads its file from the repo into memory, so a larger file
# is not served, and the memory of a worker grows up to this value for each of those requests that
# it answers at once (THREADS in the Makefile). It must be an integer greater than 0
MAX_MEDIA_FILE_SIZE = 16 * 1024 * 1024
# Media servers whose images, videos, and audio the statements and pages of courses may show, e.g.
# the ones of the institution: names of hosts, without https:// nor port, such as
# 'media.example.edu', or '*.example.edu' for all the hosts under a domain (not example.edu
# itself). Only https in its default port is allowed. The browsers of students get the files from
# those servers, which know the addresses of the students, so name only servers that you trust, and
# never a domain where anybody may publish, e.g. '*.github.io'. Empty, courses may only show the
# files of their repos
MEDIA_HOSTS = []
# Secret key that signs the session cookies and the CSRF tokens. Anyone who knows it can log in as
# any user, so it must be set in config.py: the frontend refuses to start without it or with fewer
# than 32 characters. make config adds a random one to config.py
SECRET_KEY = ''
# Minutes without activity of the user after which a session ends, unless the user trusts its
# computer in their preferences (a personal device): then it ends after TRUSTED_SESSION_DAYS days
# without use, also after the browser closes. Integers greater than 0
SESSION_IDLE_MINUTES = 30
TRUSTED_SESSION_DAYS = 30
# Number of reverse proxies (e.g. Apache, see readme.adoc) between clients and this server. Login
# limits and logs use the address of the client, which proxies send in X-Forwarded-For. Use 0 if
# clients connect directly, otherwise they could fake that header to avoid the limits
TRUSTED_PROXIES = 0
# Public address of this site, as users type it, e.g. 'https://vygoj.ucr.ac.cr', without a final
# slash. Single sign-on (SSO) providers send users back to its callback URLs, which must match the
# ones registered in the provider exactly. Empty takes the address of each request, which is enough
# for development, but behind a reverse proxy it may be http:// instead of https://
SITE_URL = ''
# Client secrets of the SSO providers, by the alias of each provider (the alias is chosen when an
# administrator adds the provider in /admin/users), e.g. {'ucr': 'the secret given by the SSO
# team'}. Secrets are credentials, so they are written here in the server, never in the database
# or in the web forms. A provider without secret is used as a public client, with PKCE only
SSO_CLIENT_SECRETS = {}
