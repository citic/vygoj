""" Manage the frontend from the command line of the server:

    python manage.py admin [username]                    # make admin
    python manage.py log output.zip                      # the activity log and its analysis tables
    python manage.py submissions output.zip              # the code of the runs, by submission
    python manage.py repo-job kind username [repo_id]    # a background job of a repo of a user
    python manage.py pull username repo                  # clone or pull a professor repo now
    python manage.py activity                            # count the activity of the users again
    python manage.py grades                              # the grades of the students again
    python manage.py check-backends                      # the last stop and the backends, at start
    python manage.py bare-repos                          # convert the old clones, once

admin creates an administrator, or resets the password of a user and makes it administrator. It
runs in the server, so the first administrator, and one who lost their password, never depend on
the web application, where administrators give and take the role of the others, and import
users from files. The tables of the database are not made here: make database applies the
migrations of the migrations/ folder before admin and the servers start. log and submissions
write the archives that administrators download from the web application. repo-job runs a job on
the student repo of a user (solutions, history, or push), or on one of their professor repos,
given by its id (pull); the web application starts it in the background (see repo_jobs.py).
pull runs the pull job of the professor repo of the user in the given folder (e.g. pexercises) in
the foreground, as its button in the web does, so a developer may pull their local origin after
each change, e.g. from their editor (see "Local origins" in design/readme.adoc).
activity makes the daily totals of the activity of the users and the history of the grades of the
students again from the activity log, e.g. to count what they did before VygOJ had them, or after a
change of TIME_ZONE (make activity).
grades calculates the grades of the students in all the sections again, e.g. to store the ones of
the sections before VygOJ kept them (make grades).
check-backends runs before the servers start (make runs it): it checks whether the frontend stopped
in order after its last start, and compares the limits of the backends with config.py; it logs the
start event with the limits of both, writes the errors and warnings to the standard error, and
keeps them for the Reports page of the administrators. bare-repos converts the clones of professor
repos made before clones were bare, once, when that version is deployed. Their logic lives in
users.py, activity_log.py, daily_activity.py, courses/grade_history.py, courses/course_grade.py,
repo_jobs.py, reports.py, and professor_repo.py, so the web application may reuse it """
import getpass
import sys

from werkzeug.security import generate_password_hash

import daily_activity
from db import db
from activity_log import log_event, log_folder, read_events, write_archive
from courses import course_grade, grade_history
from courses.course_controller import CourseController
from courses.course_section import repo_commits
from main import app
from repos.git_repo import GitError
from repos.professor_repo import ProfessorRepo
from repos.repo_jobs import RepoJob, RepoJobError
from reports import StartCheck
from users import (MAX_PASSWORD_LENGTH, MAX_USERNAME_LENGTH, MIN_ADMIN_PASSWORD_LENGTH,
    LoginAttempt, User, sorted_roles)

USAGE = ('Usage: python manage.py admin [username] | log output.zip'
    ' | submissions output.zip | repo-job kind username [repo_id] | pull username repo'
    ' | activity | grades | check-backends | bare-repos')

# Administrators ----------------------------------------------------------------------------------

def ask_text(prompt: str, max_length: int) -> str:
    """ Ask a line of text until it is not empty and it fits in the database column """
    while True:
        text = input(prompt).strip()
        if 0 < len(text) <= max_length:
            return text
        print(f'It must have between 1 and {max_length} characters')

def ask_password() -> str:
    """ Ask the new password twice, without showing it, until both are equal and valid """
    while True:
        password = getpass.getpass('New password: ')
        if not MIN_ADMIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
            print(f'It must have between {MIN_ADMIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH} '
                'characters')
        elif password != getpass.getpass('Repeat the new password: '):
            print('Passwords do not match')
        else:
            return password

def manage_admin(username: str = None) -> int:
    """ Ask the data of the administrator and store it. Return the exit status """
    username = (username.strip() if username is not None
        else ask_text('Username: ', MAX_USERNAME_LENGTH))
    if not 0 < len(username) <= MAX_USERNAME_LENGTH:
        print(f'The username must have between 1 and {MAX_USERNAME_LENGTH} characters',
            file=sys.stderr)
        return 1
    user = db.session.scalar(db.select(User).filter_by(username=username))
    event = 'user_admin' if user else 'user_create'
    if user:
        print(f'User {username} exists with roles {" ".join(user.roles)}: its password will be '
            'reset, and it will be admin too')
    else:
        print(f'User {username} does not exist: it will be created with role admin')
        user = User(username=username, fullname=ask_text('Full name: ', 128), roles=[])
        db.session.add(user)
    user.password_hash = generate_password_hash(ask_password())
    # The other roles are kept, e.g. a professor who is also administrator
    user.roles = sorted_roles({ *user.roles, 'admin' })
    # A suspended user made administrator must be able to log in
    user.status = 'active'
    # A forgotten password may have blocked the logins of the administrator
    db.session.execute(db.delete(LoginAttempt).filter(LoginAttempt.username == username))
    db.session.commit()
    log_event(event, { 'source': 'make admin' }, user=username, role=user.roles)
    print(f'Administrator {username} is ready, log in at /user')
    return 0

# Activity log -----------------------------------------------------------------------------------

def export_archive(kind: str, output: str = None) -> int:
    """ Write the archive of the activity log of the given kind (log or submissions) to the output
    file. Return the exit status """
    if output is None:
        print(USAGE, file=sys.stderr)
        return 2
    with open(output, 'wb') as file:
        write_archive(kind, file, CourseController.load_all_courses)
    print(f'manage: {kind} archive written to {output}')
    return 0

def count_activity() -> int:
    """ Make the daily totals of the activity of the users (daily_activity.py) and the history of
    the grades of the students (courses/grade_history.py) again from the activity log. Return the
    exit status """
    rows = daily_activity.rebuild(read_events(log_folder()))
    print(f'manage: activity counted from the log: {rows} rows')
    rows = grade_history.rebuild(read_events(log_folder()))
    print(f'manage: history of the grades made from the log: {rows} rows')
    return 0

def store_grades() -> int:
    """ Calculate the grades of the students of all the sections again (courses/course_grade.py).
    Return the exit status: 1 if the course of a section could not be loaded """
    count, failed = course_grade.rebuild()
    print(f'manage: grades of the students of {count - len(failed)} sections stored')
    if failed:
        print('manage: the courses of these sections could not be loaded, so their grades did not '
            f'change: {", ".join(failed)}', file=sys.stderr)
    return 1 if failed else 0

# Repos of the users -------------------------------------------------------------------------------

def run_repo_job(kind: str = None, username: str = None, repo_id: str = None) -> int:
    """ Run the job of the kind on the student repo of the user, or on their professor repo of
    the given id. Return the exit status """
    try:
        job = RepoJob(username, kind, int(repo_id) if repo_id is not None else None)
    except ValueError:
        job = None
    if not job or not username:
        print(USAGE, file=sys.stderr)
        return 2
    return job.run()

def pull_repo(username: str = None, folder: str = None) -> int:
    """ Run the pull job of the professor repo of the user whose clone is in the folder, in this
    process, and print its result. Return the exit status: 0 if it was done """
    if not username or not folder:
        print(USAGE, file=sys.stderr)
        return 2
    repo = ProfessorRepo.of_folder(username, folder)
    if not repo:
        print(f'manage: {username} has no professor repo {folder}', file=sys.stderr)
        return 1
    job = RepoJob(username, 'pull', repo.id)
    try:
        status = job.run_here()
    except RepoJobError as error:
        print(f'manage: pull of {username}/{folder} did not start: {error.code}', file=sys.stderr)
        return 1
    state = job.state()
    courses = f', {state["courses"]} courses' if 'courses' in state else ''
    print(f'manage: pull of {username}/{folder}: {state["state"]}, {state.get("message")}'
        f'{courses}', file=sys.stderr if status else sys.stdout)
    return status

def convert_repos() -> int:
    """ Convert the clones of the professor repos made before clones were bare, keeping the
    commits of their sections (ProfessorRepo.convert_clone()). Return the exit status: 1 if a clone
    could not be converted """
    # TODO(jhc): remove after every server converted its clones
    status = 0
    for repo in db.session.scalars(db.select(ProfessorRepo).order_by(ProfessorRepo.id)).all():
        try:
            result = repo.convert_clone(repo_commits(repo.id))
        except (GitError, OSError) as error:
            result, status = f'failed: {error}', 1
        print(f'manage: {repo.user.username}/{repo.folder}: {result}')
    return status

# Start --------------------------------------------------------------------------------------------

def check_backends() -> int:
    """ Check whether the frontend stopped in order after its last start, ask the backends for
    their status, log the start of the frontend with the limits of config.py and of the backends
    (the start event), write the errors and warnings to the standard error, and keep them for the
    Reports page. Return 0 even with errors, so the server starts anyway: a backend may start
    later, and the others judge meanwhile """
    check = StartCheck.run()
    StartCheck.log_start(check)
    lines = StartCheck.lines(check)
    for line in lines:
        print(line, file=sys.stderr)
    try:
        StartCheck.save(check)
    except OSError as error:
        print(f'error: the report of the start could not be written: {error}', file=sys.stderr)
    errors = sum(line.startswith('error:') for line in lines)
    print(f'manage: frontend and {len(check["backends"])} backends checked: {errors} errors, '
        f'{len(lines) - errors} warnings, see /admin/reports')
    return 0

# Main --------------------------------------------------------------------------------------------

# Subcommands and the functions that run them with optional arguments: one, or the number in
# MAX_ARGUMENTS
COMMANDS = {
    'admin': manage_admin,
    'log': lambda output=None: export_archive('log', output),
    'submissions': lambda output=None: export_archive('submissions', output),
    'repo-job': run_repo_job,
    'pull': pull_repo,
    'activity': count_activity,
    'grades': store_grades,
    'check-backends': check_backends,
    'bare-repos': convert_repos,
}
MAX_ARGUMENTS = { 'repo-job': 3, 'pull': 2, 'activity': 0, 'grades': 0, 'check-backends': 0,
    'bare-repos': 0 }

def main() -> int:
    """ Run the subcommand of the command line. Return the exit status: 0 on success """
    if (len(sys.argv) < 2 or sys.argv[1] not in COMMANDS
            or len(sys.argv) - 2 > MAX_ARGUMENTS.get(sys.argv[1], 1)):
        print(USAGE, file=sys.stderr)
        return 2
    with app.app_context():
        return COMMANDS[sys.argv[1]](*sys.argv[2:])

if __name__ == '__main__':
    try:
        STATUS = main()
    except (KeyboardInterrupt, EOFError):
        print('\nCancelled, nothing was changed', file=sys.stderr)
        STATUS = 1
    # The only exit point. Everything was released when main() returned; the status tells the
    # shell and make whether the command failed
    sys.exit(STATUS)
