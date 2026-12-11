""" Settings of the frontend: the defaults of config/defaults.py, replaced by the settings of this
server, if any: the file of the VYGOJ_CONFIG environment variable, or else config/config.py. Every
setting is defined in defaults.py, so the code needs no fallback values. The tests use a file of
their own, with a temporary database and data folder, which the processes started by the frontend
(e.g. manage.py repo-job) inherit with the environment. main.py loads them in the app, and
gunicorn_conf.py in the master process of gunicorn, which does not load the app. A setting that is
not valid raises SettingsError, which stops the frontend with its message only
(show_settings_errors()) """
import os
import sys

import flask

# Folder of the frontend, with config/ and src/
APP_PATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def config_file() -> str:
    """ Return the path of the settings of this server, which may not exist """
    return os.environ.get('VYGOJ_CONFIG') or os.path.join(APP_PATH, 'config', 'config.py')

def load_settings(config: flask.Config):
    """ Load the defaults, and then the settings of this server, into config """
    config.from_pyfile(os.path.join(APP_PATH, 'config', 'defaults.py'))
    config.from_pyfile(config_file(), silent=True)

class SettingsError(RuntimeError):
    """ A setting of config.py that is not valid, so the frontend does not start. Its message names
    the setting and tells how to fix it """

def show_settings_errors():
    """ Make a SettingsError that no one catches write only its message to the standard error,
    without the traceback that would hide it (e.g. in the output of make, flask, or manage.py);
    the process ends with status 1, as with any uncaught exception. Other exceptions keep their
    traceback. gunicorn catches the errors of its workers, and logs them with their traceback """
    previous = sys.excepthook
    def hook(kind, error, traceback):
        if issubclass(kind, SettingsError):
            print(f'error: {error}', file=sys.stderr)
        else:
            previous(kind, error, traceback)
    sys.excepthook = hook
