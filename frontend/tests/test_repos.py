""" Repositories section of the home page: the SSH key of each user, the origin of their student
repo, its background jobs (zips and push), and the professor repos with their clones and pulls.
Jobs run in the process of the test, with a fake process for their start, except one that runs
manage.py as the server does; pulls clone a local repo instead of one of a Git host. See "Student
repos", "Repositories section", and "Professor repositories and courses" in design/readme.adoc """
import datetime
import io
import json
import os
import pathlib
import shutil
import signal
import stat
import time
import zipfile

import pytest

import conftest
import support
from courses.repo_course import RepoCourse
from db import db
import manage
from repos import professor_repo, repo_jobs
from repos.disk_space import RepoQuota, pack_student_repo
from repos.git_repo import GitRepo, folder_size, is_bare_repo
from repos.professor_repo import ProfessorRepo
from repos.repo_jobs import RepoJob
from repos.student_repo import StudentRepo
from runs import Run
from users import User

app = conftest.app
SOLUTION = { 'solution.c': 'int main() { return 0; }\n' }
ORIGIN = 'git@github.com:ann/solutions.git'

class FakeProcess:
    """ A process of a job that ends at once, in place of subprocess.Popen() """
    started = []

    def __init__(self, args, **_):
        FakeProcess.started.append(args)

    def poll(self) -> int:
        """ The process ended """
        return 0

@pytest.fixture(name='fake_processes')
def fixture_fake_processes(monkeypatch) -> list:
    """ Jobs start a fake process, and the test gets the commands they started """
    FakeProcess.started = []
    monkeypatch.setattr(repo_jobs.subprocess, 'Popen', FakeProcess)
    return FakeProcess.started

@pytest.fixture(name='run_job')
def fixture_run_job(monkeypatch):
    """ Return a function that runs a job in the process of the test, as manage.py repo-job does,
    without lowering the priority of the tests """
    monkeypatch.setattr(os, 'nice', lambda increment: 0)
    handler = signal.getsignal(signal.SIGALRM)
    def run_job(username: str, kind: str, repo_id: int = None) -> int:
        with app.app_context():
            job = RepoJob(username, kind, repo_id)
            # The request that starts a job writes its state first
            job.write_state(state='running', started=int(time.time()))
            return job.run()
    yield run_job
    signal.signal(signal.SIGALRM, handler)

def state(client) -> dict:
    """ Return the state of the repos of the logged user """
    response = client.get('/user/repo')
    assert response.status_code == 200 and response.headers['Cache-Control'] == 'no-store'
    return response.get_json()

def run_solution(client):
    """ Run the solution in the problem sum, so the student repo has a version """
    response = client.post_json('/problem/CI0112/sum', { 'action': 'run', 'language': 'C',
        'files': SOLUTION })
    assert response.status_code == 200

@pytest.fixture(name='solved')
def fixture_solved(client, professor, course_repo, backend):
    """ The professor, logged in, with a version of a solution in their student repo """
    assert course_repo and backend
    client.login(professor)
    run_solution(client)
    return client

def student_repo_size(username: str) -> int | None:
    """ Return the stored size of the student repo of the user """
    with app.app_context():
        return db.session.scalar(db.select(User.student_repo_size).filter_by(username=username))

def repo_size(repo_id: int = 1) -> int | None:
    """ Return the stored size of the professor repo of the given id """
    with app.app_context():
        return db.session.get(ProfessorRepo, repo_id).repo_size

# State and SSH key --------------------------------------------------------------------------------

def test_runs_store_the_size_of_the_student_repo(client, professor, course_repo, backend,
        data_folder):
    """ Each run stores the size of the student repo, which the users page shows """
    assert course_repo and backend
    client.login(professor)
    assert student_repo_size('prof') is None
    run_solution(client)
    size = student_repo_size('prof')
    assert size == folder_size(str(data_folder / 'user' / 'prof' / 'student_repo')) > 0
    # Runs of a user are 5 seconds apart at least
    with app.app_context():
        db.session.execute(db.update(Run).values(
            started=Run.started - datetime.timedelta(minutes=1)))
        db.session.commit()
    response = client.post_json('/problem/CI0112/sum', { 'action': 'run', 'language': 'C',
        'files': { 'solution.c': 'int main() { return 1; }\n' } })
    assert response.status_code == 200 and student_repo_size('prof') > size

def test_state_of_the_repos(client, student, professor, data_folder):
    """ The section shows the info of the student repo, its jobs, and the public key of the user,
    made once and readable only by the server; professor repos only for professors """
    client.login(student)
    repos = state(client)
    assert repos['info'] == { 'commits': 0, 'problems': 0, 'last_commit': None }
    assert repos['quota'] == { 'size': 0, 'limit': 100 * 1024 * 1024, 'percent': 0,
        'level': 'ok' }
    assert repos['origin'] == '' and repos['professor_repos'] is None
    assert repos['jobs'] == { 'solutions': { 'state': 'none' }, 'history': { 'state': 'none' },
        'push': { 'state': 'none' } }
    assert repos['public_key'].startswith('ssh-ed25519 ')
    assert state(client)['public_key'] == repos['public_key']
    private = data_folder / 'user' / 'ann' / 'ssh' / 'id_ed25519'
    assert stat.S_IMODE(private.stat().st_mode) == 0o600
    client.login(professor)
    other = state(client)
    assert other['professor_repos'] == [] and other['public_key'] != repos['public_key']

def test_origin(client, student, log_events):
    """ The origin is an SSH URL of a Git host, and the log keeps its host, not its path """
    client.login(student)
    response = client.post_json('/user/repo/origin', { 'origin': f'  {ORIGIN} ' })
    assert response.status_code == 200 and response.get_json() == { 'origin': ORIGIN }
    assert state(client)['origin'] == ORIGIN
    assert log_events('repo_origin')[0]['data'] == { 'host': 'github.com' }
    for origin in ('https://github.com/ann/x.git', 'git@evil.com:ann/x.git', '/tmp/repo', 42,
            None, 'ext::sh -c touch% /tmp/pwned'):
        response = client.post_json('/user/repo/origin', { 'origin': origin })
        assert response.status_code == 400 and response.get_json() == {
            'error': 'invalid_origin' }
    assert state(client)['origin'] == ORIGIN
    client.post_json('/user/repo/origin', { 'origin': '' })
    assert state(client)['origin'] == ''

# Jobs of the student repo -------------------------------------------------------------------------

def test_start_jobs(client, student, fake_processes, log_events):
    """ A job starts manage.py repo-job in the background, one of each kind at a time """
    client.login(student)
    response = client.post('/user/repo/solutions')
    assert response.status_code == 202 and response.get_json()['state'] == 'running'
    assert fake_processes[0][-3:] == ['repo-job', 'solutions', 'ann']
    response = client.post('/user/repo/solutions')
    assert response.status_code == 409 and response.get_json() == { 'error': 'running' }
    assert client.post('/user/repo/history').status_code == 202
    for kind in ('pull', 'hack', '..'):
        assert client.post(f'/user/repo/{kind}').status_code == 404
    assert [event['data'] for event in log_events('repo_job')] == [{ 'kind': 'solutions' },
        { 'kind': 'history' }]

def test_jobs_limits(client, student, fake_processes, monkeypatch):
    """ A job starts a minute after the last start of its kind at least, and the server runs at
    most REPO_MAX_JOBS jobs """
    assert fake_processes is not None
    client.login(student)
    with app.app_context():
        RepoJob('ann', 'push').write_state(state='done', started=int(time.time()),
            finished=int(time.time()))
    response = client.post('/user/repo/push')
    assert response.status_code == 409 and response.get_json() == { 'error': 'too_soon' }
    monkeypatch.setitem(app.config, 'REPO_MAX_JOBS', 0)
    response = client.post('/user/repo/solutions')
    assert response.status_code == 503 and response.get_json() == { 'error': 'busy' }

def zip_names(response) -> list:
    """ Return the names of the files of the zip of the response """
    assert response.status_code == 200 and response.mimetype == 'application/zip'
    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        return [name for name in archive.namelist() if not name.endswith('/')]

def test_zip_jobs(solved, run_job):
    """ The zips of the last solutions and of the history are made and downloaded """
    assert run_job('prof', 'solutions') == 0 and run_job('prof', 'history') == 0
    jobs = state(solved)['jobs']
    assert jobs['solutions']['state'] == 'done' and jobs['solutions']['expires']
    names = zip_names(solved.get('/user/repo/solutions.zip'))
    assert names == ['CI0112/0000x00000/sum/src/solution.c']
    names = zip_names(solved.get('/user/repo/history.zip'))
    assert 'student_repo/CI0112/0000x00000/sum/src/solution.c' in names
    assert 'student_repo/.git/HEAD' in names
    assert not any('FETCH_HEAD' in name or '/logs/' in name for name in names)
    assert solved.get('/user/repo/other.zip').status_code == 404

def test_zips_of_old_versions_are_deleted(solved, run_job):
    """ A new version of a solution makes the zip old: it is deleted, and made again """
    run_job('prof', 'solutions')
    with app.app_context():
        db.session.execute(db.update(Run).values(started=Run.started
            - datetime.timedelta(seconds=10)))
        db.session.commit()
    solved.post_json('/problem/CI0112/sum', { 'action': 'run', 'language': 'C',
        'files': { 'solution.c': 'int main() { return 1; }' } })
    assert state(solved)['jobs']['solutions'] == { 'state': 'none' }
    assert solved.get('/user/repo/solutions.zip').status_code == 404

def test_jobs_of_an_empty_repo(client, student, run_job):
    """ A repo without solutions has nothing to zip nor push """
    client.login(student)
    client.get('/user/repo')
    assert run_job('ann', 'solutions') == 1
    assert state(client)['jobs']['solutions']['message'] == 'empty'
    assert client.get('/user/repo/solutions.zip').status_code == 404

def test_push_without_origin(solved, run_job):
    """ A push needs an origin """
    assert run_job('prof', 'push') == 1
    assert state(solved)['jobs']['push']['message'] == 'no_origin'

def test_interrupted_jobs(client, student):
    """ A job that says it runs, but whose process holds no lock after starting, was
    interrupted """
    client.login(student)
    with app.app_context():
        RepoJob('ann', 'history').write_state(state='running', started=int(time.time()) - 60)
    job = state(client)['jobs']['history']
    assert (job['state'], job['message']) == ('failed', 'interrupted')

def test_job_process(solved, data_folder, monkeypatch):
    """ A job runs in its own process, manage.py repo-job, as in the server """
    config = data_folder.parent / 'config.py'
    conftest.write_config(str(config), { **conftest.SETTINGS, 'DATA_FOLDER': str(data_folder) })
    monkeypatch.setenv('VYGOJ_CONFIG', str(config))
    assert solved.post('/user/repo/solutions').status_code == 202
    for _ in range(300):
        jobs = state(solved)['jobs']
        if jobs['solutions']['state'] != 'running':
            break
        time.sleep(0.1)
    assert jobs['solutions']['state'] == 'done', (data_folder / 'user' / 'prof' / 'jobs' /
        'solutions.log').read_text()
    assert zip_names(solved.get('/user/repo/solutions.zip')) == [
        'CI0112/0000x00000/sum/src/solution.c']

# Space of the student repos and the disk ----------------------------------------------------------

MIB = 1024 * 1024

def store_size(username: str, size: int):
    """ Store the size of the student repo of the user, as the runs that commit to it do """
    with app.app_context():
        db.session.execute(db.update(User).filter_by(username=username)
            .values(student_repo_size=size))
        db.session.commit()

def run_again(client, code: str):
    """ Run the code as a new version of the solution to the problem sum. Runs of a user are 5
    seconds apart at least, so the earlier ones are moved back in time """
    with app.app_context():
        db.session.execute(db.update(Run).values(
            started=Run.started - datetime.timedelta(minutes=1)))
        db.session.commit()
    response = client.post_json('/problem/CI0112/sum', { 'action': 'run', 'language': 'C',
        'files': { 'solution.c': code } })
    assert response.status_code == 200

def commit_count(username: str) -> int:
    """ Return the number of versions in the student repo of the user """
    with app.app_context():
        return StudentRepo(username).info()['commits']

def test_runs_stop_committing_to_a_full_student_repo(solved, log_events, monkeypatch, caplog):
    """ The run that fills the student repo commits to it, and the log of the server says so.
    The next runs are judged, and their code goes to the activity log, but the repo gets no more
    versions, and it is not measured again """
    size = student_repo_size('prof')
    monkeypatch.setitem(app.config, 'STUDENT_REPO_MAX_SIZE', size + 1)
    run_again(solved, 'int main() { return 1; }\n')
    assert commit_count('prof') == 2 and student_repo_size('prof') > size
    assert 'the student repo of prof is full' in caplog.text
    full_size = student_repo_size('prof')
    run_again(solved, 'int main() { return 2; }\n')
    assert commit_count('prof') == 2 and student_repo_size('prof') == full_size
    first, *_, last = [event['data'] for event in log_events('run_new')]
    assert 'unsaved' not in first and first['student_commit']
    assert last['unsaved'] == 'repo_full' and 'student_commit' not in last and last['src']
    assert state(solved)['quota']['level'] == 'full'

def save_code(client, code: str):
    """ Save the code as the solution to the problem sum without running it, and return the
    answer """
    return client.post_json('/problem/CI0112/sum', { 'action': 'save', 'language': 'C',
        'files': { 'solution.c': code } })

def test_saves_stop_at_a_full_student_repo(solved, log_events, monkeypatch):
    """ A save to a full student repo is answered with an error, and logged as unsaved """
    monkeypatch.setitem(app.config, 'STUDENT_REPO_MAX_SIZE', student_repo_size('prof'))
    response = save_code(solved, 'int main() { return 1; }\n')
    assert response.status_code == 507 and 'is full' in response.get_json()['error']
    assert commit_count('prof') == 1
    data = log_events('save')[-1]['data']
    assert data['unsaved'] == 'repo_full' and 'student_commit' not in data

def test_saves_pack_the_student_repo(solved):
    """ A save that commits stores the new size of the student repo, as a run does """
    size = student_repo_size('prof')
    assert save_code(solved, 'int main() { return 1; }\n').status_code == 200
    assert student_repo_size('prof') > size

def test_runs_pack_the_student_repo(solved, monkeypatch):
    """ After the answer of a run that committed, the student repo packs its loose objects when
    they are more than STUDENT_REPO_GC_OBJECTS, or STUDENT_REPO_FULL_GC_OBJECTS when the repo
    is near full, to save the space that it has left """
    packs = []
    monkeypatch.setattr(GitRepo, 'pack', lambda repo, loose_objects: packs.append(loose_objects))
    run_again(solved, 'int main() { return 1; }\n')
    # The repo takes 95% of its limit
    size = student_repo_size('prof')
    monkeypatch.setitem(app.config, 'STUDENT_REPO_MAX_SIZE', size * 100 // 95)
    run_again(solved, 'int main() { return 2; }\n')
    assert packs == [6700, 670] and commit_count('prof') == 3

def test_near_full_student_repos_are_logged(solved, monkeypatch, caplog):
    """ A student repo that gets near full is logged in the log of the server once """
    assert solved
    with app.app_context():
        size = StudentRepo('prof').size()
        monkeypatch.setitem(app.config, 'STUDENT_REPO_MAX_SIZE', size * 100 // 95)
        pack_student_repo('prof', RepoQuota(0))
        assert 'the student repo of prof takes 95% of STUDENT_REPO_MAX_SIZE' in caplog.text
        caplog.clear()
        pack_student_repo('prof', RepoQuota(size))
        assert 'student repo of prof' not in caplog.text

@pytest.mark.parametrize('size, level', [(0, 'ok'), (89 * MIB + MIB // 2, 'ok'),
    (90 * MIB, 'warning'), (100 * MIB - 1, 'warning'), (100 * MIB, 'full'), (200 * MIB, 'full')])
def test_quota_of_the_student_repo(client, student, size, level):
    """ The Repositories section gets the part of its limit that the student repo takes, from
    STUDENT_REPO_WARNING_PERCENT a warning, and full at the limit """
    client.login(student)
    store_size('ann', size)
    quota = state(client)['quota']
    assert (quota['size'], quota['level']) == (size, level)

@pytest.mark.parametrize('size, warning', [(0, None),
    (90 * MIB, 'Your student repository takes 90% of its 100.0 MiB.'),
    (100 * MIB, 'Your student repository is full (100.0 MiB)')])
def test_problem_page_warns_about_the_student_repo(client, professor, course_repo, size,
        warning):
    """ The problem page warns the user whose student repo is near full or full that their runs
    will not be saved, or are no longer saved """
    assert course_repo
    client.login(professor)
    store_size('prof', size)
    page = client.get('/problem/CI0112/sum').get_data(as_text=True)
    assert ('repo_quota' in page) == bool(warning)
    if warning:
        assert warning in page
    client.logout()
    assert 'repo_quota' not in client.get('/problem/CI0112/sum').get_data(as_text=True)

def test_full_student_repos_are_zipped(solved, run_job, monkeypatch):
    """ The zips and the push do not check the size of the student repo: runs bound it, so a
    user can take a full repo away """
    monkeypatch.setitem(app.config, 'STUDENT_REPO_MAX_SIZE', 1)
    assert run_job('prof', 'solutions') == 0
    assert zip_names(solved.get('/user/repo/solutions.zip')) == [
        'CI0112/0000x00000/sum/src/solution.c']
    assert run_job('prof', 'push') == 1
    assert state(solved)['jobs']['push']['message'] == 'no_origin'

def test_low_disk(solved, log_events, monkeypatch, data_folder):
    """ Below DATA_FOLDER_MIN_FREE, the expired zips are deleted. Then runs are judged, but
    neither committed nor appended to the code file of the log, and the zips and the clones of
    professor repos do not start; a push does, it writes nothing """
    zips = data_folder / 'user' / 'ann' / 'jobs'
    zips.mkdir(parents=True)
    (zips / 'solutions.zip').write_bytes(b'old')
    (zips / 'history.zip').write_bytes(b'new')
    old = time.time() - app.config['REPO_ZIP_RETENTION'] - 60
    os.utime(zips / 'solutions.zip', (old, old))
    monkeypatch.setitem(app.config, 'DATA_FOLDER_MIN_FREE', 2 ** 62)
    run_again(solved, 'int main() { return 1; }\n')
    assert commit_count('prof') == 1
    data = log_events('run_new')[-1]['data']
    assert data['unsaved'] == 'disk_full' and 'src' not in data and 'student_commit' not in data
    response = save_code(solved, 'int main() { return 2; }\n')
    assert response.status_code == 507 and 'no space' in response.get_json()['error']
    assert commit_count('prof') == 1 and log_events('save')[-1]['data']['unsaved'] == 'disk_full'
    assert not (zips / 'solutions.zip').exists() and (zips / 'history.zip').exists()
    # Jobs start fake processes from here: git runs through subprocess too
    FakeProcess.started = []
    monkeypatch.setattr(repo_jobs.subprocess, 'Popen', FakeProcess)
    for kind in ('solutions', 'history'):
        response = solved.post(f'/user/repo/{kind}')
        assert response.status_code == 503 and response.get_json() == { 'error': 'disk_full' }
    response = solved.post_json('/user/repo/professor', { 'url': 'git@github.com:prof/c.git' })
    assert response.status_code == 201 and response.get_json()['error'] == 'disk_full'
    assert solved.post('/user/repo/push').status_code == 202
    assert FakeProcess.started == [FakeProcess.started[0]]
    assert FakeProcess.started[0][-3:] == ['repo-job', 'push', 'prof']

# Professor repos ----------------------------------------------------------------------------------

def professor_repos() -> list:
    """ Return the (url, folder) of the professor repos """
    with app.app_context():
        return db.session.execute(db.select(ProfessorRepo.url, ProfessorRepo.folder)
            .order_by(ProfessorRepo.id)).all()

def test_add_professor_repos(client, professor, fake_processes, log_events, monkeypatch):
    """ A professor adds repos with SSH URLs of the Git hosts, and their clones start """
    client.login(professor)
    response = client.post_json('/user/repo/professor', { 'url': 'git@github.com:prof/c.git' })
    assert response.status_code == 201 and response.get_json() == { 'id': 1 }
    assert fake_processes[0][-4:] == ['repo-job', 'pull', 'prof', '1']
    assert log_events('professor_repo')[0]['data'] == { 'repo_id': 1, 'host': 'github.com' }
    for url, error in [('https://github.com/prof/c.git', 'invalid_url'),
            ('git@github.com:prof/c.git', 'duplicate_name'),
            ('git@gitlab.com:other/c', 'duplicate_name'),
            ('git@github.com:prof/student_repo.git', 'reserved_name'),
            ('git@github.com:prof/jobs', 'reserved_name'),
            ('git@github.com:prof/cache.git', 'reserved_name'),
            ('git@github.com:prof/avatar.git', 'reserved_name'),
            ('git@github.com:prof/.hidden', 'invalid_name'), (None, 'invalid_url')]:
        response = client.post_json('/user/repo/professor', { 'url': url })
        assert response.status_code == 400 and response.get_json() == { 'error': error }, url
    monkeypatch.setattr(professor_repo, 'MAX_PROFESSOR_REPOS', 1)
    response = client.post_json('/user/repo/professor', { 'url': 'git@github.com:prof/d.git' })
    assert response.get_json() == { 'error': 'too_many' }
    assert professor_repos() == [('git@github.com:prof/c.git', 'c')]

def test_pull_professor_repos(client, professor, make_user, fake_processes, log_events):
    """ The button of a repo saves its URL if it changed, keeping its folder, and pulls it; other
    professors cannot pull it """
    assert fake_processes is not None
    client.login(professor)
    client.post_json('/user/repo/professor', { 'url': 'git@github.com:prof/c.git' })
    with app.app_context():
        RepoJob('prof', 'pull', 1).write_state(state='done', started=0, finished=0)
    response = client.post_json('/user/repo/professor/1', { 'url': 'git@gitlab.com:prof/new' })
    assert response.status_code == 202
    assert professor_repos() == [('git@gitlab.com:prof/new', 'c')]
    assert len(log_events('professor_repo')) == 2
    assert client.post_json('/user/repo/professor/1', { 'url': 'file:///etc' }) \
        .status_code == 400
    assert client.post_json('/user/repo/professor/1', {}).status_code == 400
    client.login(make_user('other', roles=('professor',)))
    assert client.post_json('/user/repo/professor/1', { 'url': 'git@gitlab.com:prof/new' }) \
        .status_code == 404

@pytest.fixture(name='remote')
def fixture_remote(tmp_path, professor, monkeypatch):
    """ A local repo with the sample course, as the remote of a professor repo, which pulls may
    clone in the tests: the file protocol is allowed, instead of SSH only. Its URL is a file://
    URL, not a path, which would be a local origin (see test_pull_of_a_local_origin) """
    path = tmp_path / 'remote'
    path.mkdir()
    support.write_files(str(path), support.SAMPLE_FILES)
    support.git(str(path), 'init', '--quiet', '--initial-branch=main')
    support.git(str(path), 'add', '--all')
    support.git(str(path), 'commit', '--quiet', '-m', 'Courses')
    monkeypatch.setattr(professor_repo, 'REMOTE_OPTIONS', ('-c', 'protocol.allow=always',
        '-c', 'submodule.recurse=false'))
    with app.app_context():
        db.session.add(ProfessorRepo(user_id=professor.id, url=f'file://{path}',
            folder='courses'))
        db.session.commit()
    return path

def job_state(kind: str = 'pull', username: str = 'prof', repo_id: int = 1) -> dict:
    """ Return the state of a job """
    with app.app_context():
        return RepoJob(username, kind, repo_id).state()

def test_clone_and_pull(remote, run_job, data_folder):
    """ A pull job clones the repo as a bare repo, finds its courses, and later pulls its changes
    as they are in the remote, also after a push with force. Nothing is checked out, so symbolic
    links committed to the repo are never files of the server """
    assert repo_size() is None
    assert run_job('prof', 'pull', 1) == 0
    assert job_state() | { 'started': 0, 'finished': 0 } == { 'state': 'done', 'started': 0,
        'finished': 0, 'message': 'cloned', 'courses': 1, 'skipped': [], 'invalid': 0,
        'include_errors': [] }
    clone = data_folder / 'user' / 'prof' / 'courses'
    assert is_bare_repo(str(clone)) and not (clone / 'intro').exists()
    assert support.git(str(clone), 'show', 'main:intro/sum/problem.md') == \
        support.SAMPLE_FILES['intro/sum/problem.md'].strip()
    size = repo_size()
    assert size == folder_size(str(clone)) > 0
    os.symlink('/etc/passwd', remote / 'passwd')
    (remote / 'vygoj.json').write_text('{"c": {"type": "course", "name": "CI0113",'
        ' "contents": []}}')
    support.git(str(remote), 'add', '--all')
    support.git(str(remote), 'commit', '--quiet', '--amend', '-m', 'Other course')
    assert run_job('prof', 'pull', 1) == 0
    assert job_state()['message'] == 'pulled'
    assert repo_size() == folder_size(str(clone)) > size
    assert support.git(str(clone), 'rev-parse', 'main') == support.git(str(remote), 'rev-parse',
        'main')
    assert not (clone / 'passwd').exists()
    with app.app_context():
        assert [course.name for course in RepoCourse.all_courses()] == ['CI0113']

def test_pull_reports_the_includes_that_cannot_be_used(remote, run_job):
    """ A pull finds the courses of the files that the catalog includes, and reports the ones
    whose files cannot be used, which are left out (#222) """
    catalog = json.loads(support.SAMPLE_FILES['vygoj.json'])
    support.write_files(str(remote), { 'courses/progra1.json': json.dumps(catalog['progra1']),
        'vygoj.json': json.dumps({ 'progra1': { 'include': 'courses/progra1.json' },
            'progra2': { 'include': 'courses/progra2.yaml' } }) })
    support.git(str(remote), 'add', '--all')
    support.git(str(remote), 'commit', '--quiet', '-m', 'Courses in files')
    assert run_job('prof', 'pull', 1) == 0
    pulled = job_state()
    assert (pulled['courses'], pulled['invalid']) == (1, 0)
    assert pulled['include_errors'] == [{ 'course': 'progra2', 'file': 'courses/progra2.yaml',
        'error': 'missing_file' }]
    with app.app_context():
        assert [course.name for course in RepoCourse.all_courses()] == ['CI0112']

@pytest.mark.parametrize('change, message', [('size', 'too_big'), ('catalog', 'no_catalog'),
    ('branch', 'no_main')])
def test_failed_clones(remote, run_job, monkeypatch, change, message):
    """ A clone too big is removed, a repo without configuration file has no courses, and a repo
    without main branch is not cloned """
    if change == 'size':
        monkeypatch.setitem(app.config, 'PROFESSOR_REPO_MAX_SIZE', 1000)
    elif change == 'catalog':
        support.git(str(remote), 'rm', '--quiet', 'vygoj.json')
        support.git(str(remote), 'commit', '--quiet', '-m', 'No courses')
    else:
        support.git(str(remote), 'branch', '--quiet', '-m', 'main', 'master')
    assert run_job('prof', 'pull', 1) == 1
    assert job_state()['message'] == message
    assert support.count(app, RepoCourse) == 0
    # A clone that was removed is empty, one without courses is measured, and one that was not
    # made is not
    clone = os.path.join(app.config['DATA_FOLDER'], 'user', 'prof', 'courses')
    assert repo_size() == { 'size': 0, 'catalog': folder_size(clone), 'branch': None }[change]
    if change != 'catalog':
        assert not os.path.exists(os.path.join(app.config['DATA_FOLDER'], 'user', 'prof',
            'courses'))

@pytest.mark.skipif(not shutil.which('asciidoctor'), reason='asciidoctor is not installed')
def test_pull_converts_the_pages(remote, run_job, data_folder):
    """ A pull converts the pages in AsciiDoc of the new commit, so the first visits of their
    students do not wait for them (see test_page_cache.py) """
    assert remote
    assert run_job('prof', 'pull', 1) == 0
    cache = data_folder / 'user' / 'prof' / 'cache' / 'courses'
    assert [name.rpartition('.')[2] for name in os.listdir(cache)] == ['html']

@pytest.mark.parametrize('error', [OSError, repo_jobs.JobTimeout])
def test_pull_without_converted_pages(remote, run_job, monkeypatch, error):
    """ A pull whose pages cannot be converted, e.g. because its time ends, is done anyway: the
    workers convert the pages when they load them """
    def fail(*_args):
        raise error('the pages could not be converted')
    monkeypatch.setattr(repo_jobs, 'prepare_pages', fail)
    assert remote and run_job('prof', 'pull', 1) == 0
    assert job_state()['message'] == 'cloned'

def test_pull_too_big_goes_back(remote, run_job, monkeypatch, data_folder):
    """ A pull that makes the clone too big goes back to the commit before it """
    run_job('prof', 'pull', 1)
    clone = data_folder / 'user' / 'prof' / 'courses'
    before = support.git(str(clone), 'rev-parse', 'HEAD')
    (remote / 'big.txt').write_bytes(os.urandom(200000))
    support.git(str(remote), 'add', '--all')
    support.git(str(remote), 'commit', '--quiet', '-m', 'Big file')
    size = sum(path.stat().st_size for path in clone.rglob('*') if path.is_file())
    monkeypatch.setitem(app.config, 'PROFESSOR_REPO_MAX_SIZE', size + 1000)
    assert run_job('prof', 'pull', 1) == 1
    assert job_state()['message'] == 'too_big'
    assert support.git(str(clone), 'rev-parse', 'HEAD') == before
    assert repo_size() == folder_size(str(clone))

def test_clone_does_not_follow_a_link(remote, run_job, data_folder, tmp_path):
    """ A folder of a repo that is a symbolic link is never pulled, so a pull never resets other
    files of the server """
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    (data_folder / 'user' / 'prof').mkdir(parents=True)
    os.symlink(elsewhere, data_folder / 'user' / 'prof' / 'courses')
    assert remote and run_job('prof', 'pull', 1) == 1
    assert not list(elsewhere.iterdir())

def test_git_runs_without_hooks_of_the_repo(remote, run_job, data_folder, tmp_path):
    """ Hooks of a clone never run, e.g. the one of the refs that a pull changes """
    run_job('prof', 'pull', 1)
    marker = tmp_path / 'hook_ran'
    hook = data_folder / 'user' / 'prof' / 'courses' / 'hooks' / 'reference-transaction'
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f'#!/bin/sh\ntouch {marker}\n')
    hook.chmod(0o755)
    support.git(str(remote), 'commit', '--quiet', '--allow-empty', '-m', 'Empty')
    run_job('prof', 'pull', 1)
    assert not marker.exists()

def test_jobs_of_repos_out_of_range(client, professor, run_job):
    """ A job of manage.py with an id of a repo larger than the column fails as for a repo that
    does not exist, without an error of the database (#178) """
    assert client and professor
    assert run_job('prof', 'pull', 2**40) == 1
    assert job_state('pull', 'prof', 2**40)['message'] == 'failed'

def test_jobs_of_other_users_folders(client, student, run_job, data_folder):
    """ The kind and username of a job never make a path out of the folder of its user """
    assert client and student and run_job
    with app.app_context():
        for kind, repo_id in (('../x', None), ('pull', None), ('solutions', 1), ('pull', -1),
                ('pull', True)):
            with pytest.raises(ValueError):
                RepoJob('ann', kind, repo_id)
    assert not (data_folder / 'x').exists()

# Local origins (development) ----------------------------------------------------------------------

def working_copy(path, files: dict = None) -> str:
    """ Make a working copy of a git repo in the folder, as a professor has in their computer,
    with the files committed (the sample course by default), and return its real path """
    path.mkdir(parents=True)
    support.write_files(str(path), support.SAMPLE_FILES if files is None else files)
    support.git(str(path), 'init', '--quiet', '--initial-branch=main')
    support.git(str(path), 'add', '--all')
    support.git(str(path), 'commit', '--quiet', '-m', 'Courses')
    return os.path.realpath(path)

@pytest.fixture(name='local_origins')
def fixture_local_origins(tmp_path, monkeypatch, data_folder):
    """ Local origins on, as in development: FLASK_DEBUG and a folder of REPO_LOCAL_ORIGINS out of
    the data folder, with a working copy of the sample course, courses, whose real path it
    returns. Its .gitignore leaves out secret.txt """
    assert data_folder
    root = tmp_path / 'dev'
    monkeypatch.setenv('FLASK_DEBUG', '1')
    monkeypatch.setitem(app.config, 'REPO_LOCAL_ORIGINS', [str(root)])
    return working_copy(root / 'courses', { **support.SAMPLE_FILES, '.gitignore': 'secret.txt\n' })

def add_local_repo(professor, url: str):
    """ Add the professor repo courses with the URL, as the page does with a valid one """
    with app.app_context():
        db.session.add(ProfessorRepo(user_id=professor.id, url=url, folder='courses'))
        db.session.commit()

def git_state(path: str) -> dict:
    """ Return what git keeps of a working copy: its refs, objects, index, config, and status """
    files = ('index', 'config', 'HEAD')
    return {
        'refs': support.git(path, 'for-each-ref'),
        'objects': sorted(str(file) for file in (pathlib.Path(path) / '.git' / 'objects')
            .rglob('*')),
        **{ name: (pathlib.Path(path) / '.git' / name).read_bytes() for name in files },
        'status': support.git(path, 'status', '--porcelain', '--ignored'),
    }

def test_local_origin_urls(client, professor, local_origins, monkeypatch, log_events):
    """ In development, the URL of a professor repo may be the folder of a working copy inside a
    folder of REPO_LOCAL_ORIGINS, kept as its real path; the page gets those folders, and the log
    tells that the repo is local, never its path. Paths out of them, through links or .., without
    git, or in the data folder are invalid, and so is any path without FLASK_DEBUG or folders """
    # Clones do not start: the state of the repos runs git, which fake processes would replace
    monkeypatch.setattr(RepoJob, 'start', lambda job: None)
    client.login(professor)
    root = pathlib.Path(app.config['REPO_LOCAL_ORIGINS'][0])
    tmp_path = root.parent
    response = client.post_json('/user/repo/professor', { 'url': f' {root}/./courses/ ' })
    assert response.status_code == 201
    assert professor_repos() == [(local_origins, 'courses')]
    assert log_events('professor_repo')[0]['data'] == { 'repo_id': 1, 'host': 'local' }
    assert state(client)['local_origins'] == [str(root)]
    outside = working_copy(tmp_path / 'outside')
    (root / 'plain').mkdir()
    os.symlink(outside, root / 'link')
    inside_data = working_copy(tmp_path / 'data' / 'inside')
    control = working_copy(root / 'new\nline')
    monkeypatch.setitem(app.config, 'REPO_LOCAL_ORIGINS', [str(root), str(tmp_path / 'data')])
    for url in (outside, f'{root}/../outside', str(root / 'link'), str(root / 'plain'),
            str(root / 'missing'), 'dev/courses', control, inside_data):
        response = client.post_json('/user/repo/professor', { 'url': url })
        assert response.get_json() == { 'error': 'invalid_url' }, url
    working_copy(root / 'other')
    monkeypatch.delenv('FLASK_DEBUG')
    assert client.post_json('/user/repo/professor', { 'url': str(root / 'other') }) \
        .get_json() == { 'error': 'invalid_url' }
    assert 'local_origins' not in state(client)
    monkeypatch.setenv('FLASK_DEBUG', '1')
    monkeypatch.setitem(app.config, 'REPO_LOCAL_ORIGINS', [])
    assert client.post_json('/user/repo/professor', { 'url': str(root / 'other') }) \
        .get_json() == { 'error': 'invalid_url' }
    assert professor_repos() == [(local_origins, 'courses')]

def test_pull_of_a_local_origin(professor, local_origins, run_job, data_folder):
    """ A pull of a local origin brings the branch checked out in the working copy, and commits
    its working tree to the clone, with the changes that are not committed yet: the new files,
    but not the ignored ones, and links as links. The working copy never changes, and the same
    files make the same commit, so its pages are not converted again """
    add_local_repo(professor, local_origins)
    assert run_job('prof', 'pull', 1) == 0
    assert job_state()['message'] == 'cloned'
    clone = str(data_folder / 'user' / 'prof' / 'courses')
    assert is_bare_repo(clone)
    head = support.git(local_origins, 'rev-parse', 'HEAD')
    assert support.git(clone, 'rev-parse', 'main') == head
    work = pathlib.Path(local_origins)
    support.git(local_origins, 'checkout', '--quiet', '-b', 'draft')
    (work / 'intro' / 'sum' / 'problem.md').write_text('# Sum, changed\n')
    (work / 'notes.txt').write_text('New\n')
    (work / 'secret.txt').write_text('Ignored\n')
    (work / 'excluded.txt').write_text('Excluded\n')
    (work / '.git' / 'info').mkdir(exist_ok=True)
    (work / '.git' / 'info' / 'exclude').write_text('excluded.txt\n')
    os.symlink('/etc/passwd', work / 'passwd')
    before = git_state(local_origins)
    assert run_job('prof', 'pull', 1) == 0
    assert job_state()['message'] == 'pulled'
    assert git_state(local_origins) == before
    snapshot = support.git(clone, 'rev-parse', 'main')
    assert support.git(clone, 'rev-parse', 'main^') == head
    assert support.git(clone, 'show', 'main:intro/sum/problem.md') == '# Sum, changed'
    assert support.git(clone, 'show', 'main:notes.txt') == 'New'
    assert support.git(clone, 'ls-tree', '--name-only', 'main', 'secret.txt', 'excluded.txt') == ''
    assert support.git(clone, 'ls-tree', 'main', 'passwd').startswith('120000 blob ')
    assert not os.path.exists(os.path.join(clone, 'passwd'))
    with app.app_context():
        assert [course.commit for course in RepoCourse.all_courses()] == [snapshot]
    assert run_job('prof', 'pull', 1) == 0
    assert support.git(clone, 'rev-parse', 'main') == snapshot
    # A commit of every change leaves nothing else in the working tree
    support.git(local_origins, 'add', '--all')
    support.git(local_origins, 'commit', '--quiet', '-m', 'Draft')
    assert run_job('prof', 'pull', 1) == 0
    assert support.git(clone, 'rev-parse', 'main') == support.git(local_origins, 'rev-parse',
        'HEAD')

@pytest.mark.parametrize('change', ['debug', 'folders'])
def test_local_origins_off_stop_their_pulls(professor, local_origins, run_job, monkeypatch,
        change):
    """ A stored URL of a local origin is not pulled without FLASK_DEBUG or REPO_LOCAL_ORIGINS,
    e.g. in production, and the clone stays as it was """
    add_local_repo(professor, local_origins)
    assert run_job('prof', 'pull', 1) == 0
    clone = os.path.join(app.config['DATA_FOLDER'], 'user', 'prof', 'courses')
    before = support.git(clone, 'rev-parse', 'main')
    (pathlib.Path(local_origins) / 'notes.txt').write_text('New\n')
    if change == 'debug':
        monkeypatch.delenv('FLASK_DEBUG')
    else:
        monkeypatch.setitem(app.config, 'REPO_LOCAL_ORIGINS', [])
    assert run_job('prof', 'pull', 1) == 1
    assert job_state()['message'] == 'invalid_url'
    assert support.git(clone, 'rev-parse', 'main') == before

def test_pulls_of_local_origins_are_closer(client, professor, local_origins, fake_processes):
    """ A local origin may be pulled 5 seconds after its last pull, instead of a minute """
    assert fake_processes is not None
    client.login(professor)
    client.post_json('/user/repo/professor', { 'url': local_origins })
    client.post_json('/user/repo/professor', { 'url': 'git@github.com:prof/c.git' })
    for repo_id in (1, 2):
        with app.app_context():
            RepoJob('prof', 'pull', repo_id).write_state(state='done',
                started=int(time.time()) - 10)
    url = { 1: local_origins, 2: 'git@github.com:prof/c.git' }
    assert client.post_json('/user/repo/professor/1', { 'url': url[1] }).status_code == 202
    response = client.post_json('/user/repo/professor/2', { 'url': url[2] })
    assert response.status_code == 409 and response.get_json() == { 'error': 'too_soon' }

def test_pull_from_the_command_line(professor, local_origins, run_job, capsys):
    """ manage.py pull runs the pull of a repo of a user, given by its folder, in its own process,
    and tells its result """
    # run_job keeps the priority of the tests and the handler of their alarms
    assert run_job
    add_local_repo(professor, local_origins)
    with app.app_context():
        assert manage.pull_repo('prof', 'courses') == 0
        assert 'pull of prof/courses: done, cloned, 1 courses' in capsys.readouterr().out
        assert manage.pull_repo('prof', 'other') == 1
        assert manage.pull_repo('prof') == 2
    assert job_state()['message'] == 'cloned'
