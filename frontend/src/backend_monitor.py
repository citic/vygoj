""" The page where the administrators monitor the backends (/admin/monitor, #162): the last sample
of each one (backend_samples.py), the history of its load (load_history.py), and the runs in
progress. The page refreshes itself at the rate that the administrator chooses
(static/js/admin/monitor.js), and each refresh takes a sample if the last one is older than the
rate, so the page shows at once the effect of a change. See "Monitor of the backends" in
design/readme.adoc """
import datetime

import flask
from babel.dates import format_time
from flask_babel import get_locale, gettext

from backend_samples import SAMPLE_INTERVAL, BackendSample
from courses.section_calendar import time_zone
from db import db
from load_history import past_loads, today_loads
from runs import Run
from users import User, require_admin

# Seconds between the refreshes of the page: at least, and at most
MIN_REFRESH, MAX_REFRESH = 1, 3600
# Runs in progress that the page shows, the oldest ones
MAX_RUNS_SHOWN = 100

class MonitorController:
    """ The page of the monitor, and the parts of it that the page asks for: the ones that change,
    and the days before today """

    @staticmethod
    def show():
        """ Show the page, with the last sample """
        require_admin()
        return flask.render_template('monitor.html', it={
            'title': gettext('Monitor'),
            'user': flask.session.get('user'),
            'refresh_rate': SAMPLE_INTERVAL,
            'min_refresh': MIN_REFRESH,
            'max_refresh': MAX_REFRESH,
            **monitor_state(),
        })

    @staticmethod
    def show_state():
        """ Return the HTML of the parts that change, with a sample that is less than max_age
        seconds old, a parameter of the URL """
        require_admin()
        max_age = flask.request.args.get('max_age', SAMPLE_INTERVAL, type=int)
        BackendSample.take(min(max(max_age, MIN_REFRESH), SAMPLE_INTERVAL), wait=True)
        return flask.render_template('monitor_state.html', it=monitor_state())

    @staticmethod
    def show_days():
        """ Return the HTML of the load of a backend in the days before today, given by its address
        in the URL, or 404 if it is not one of BACKENDS """
        require_admin()
        uris = BackendSample.uris()
        uri = flask.request.args.get('backend')
        if uri not in uris:
            flask.abort(404)
        # The number of the backend in the ids of the elements of the page
        return flask.render_template('monitor_days.html', it={
            'number': uris.index(uri) + 1, 'days': past_loads(uri) })

def clock_text(moment: datetime.datetime) -> str:
    """ Return the time of the moment with its seconds, in the time zone of the sections, e.g.
    2:05:09 PM """
    local = moment.astimezone(time_zone())
    return format_time(local, 'medium', tzinfo=local.tzinfo, locale=get_locale())

def monitor_state() -> dict:
    """ Return what the page shows: the last sample, the load of today, and the runs in progress """
    samples = BackendSample.current()
    now = datetime.datetime.now(datetime.timezone.utc)
    return {
        'taken': clock_text(samples[0].taken) if samples else None,
        'samples': samples,
        'loads': today_loads(),
        'runs': runs_in_progress(now),
        'run_count': db.session.scalar(db.select(db.func.count()).select_from(Run)
            .filter(Run.in_progress(now))),
    }

def runs_in_progress(now: datetime.datetime) -> list:
    """ Return the runs in progress, at most MAX_RUNS_SHOWN, the oldest first, each one with its
    user, when it started, and the seconds since then """
    rows = db.session.execute(db.select(Run, User).join(User, User.id == Run.user_id)
        .filter(Run.in_progress(now)).order_by(Run.started, Run.id).limit(MAX_RUNS_SHOWN))
    return [{ 'run': run, 'user': user, 'started': clock_text(run.started),
        'seconds': max(int((now - run.started).total_seconds()), 0) } for run, user in rows]
