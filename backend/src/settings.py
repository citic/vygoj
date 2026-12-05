""" Settings of the backend: config/defaults.py, which explains each one, replaced by the ones of
config/config.py of each server (or of the file of the VYGOJ_CONFIG environment variable, which the
tests use). They are loaded once, when the backend starts, which stops if a limit of the runs is not
valid (limits_error() of submission.py) """
import os

import flask

from submission import limits_error

# Folder of the backend, the parent of src/
APP_PATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def load_config() -> flask.Config:
    """ Return the settings of the backend. Raise RuntimeError if a limit of the runs is not
        valid, so the backend does not judge with limits that would fail every run """
    loaded = flask.Config(APP_PATH)
    # Every setting is defined in defaults.py, so the code needs no fallback values
    loaded.from_pyfile(os.path.join(APP_PATH, 'config', 'defaults.py'))
    config_file = os.environ.get('VYGOJ_CONFIG') or os.path.join(APP_PATH, 'config', 'config.py')
    loaded.from_pyfile(config_file, silent=True)
    error = limits_error(loaded)
    if error:
        raise RuntimeError(f'{error} in {config_file}')
    return loaded

# The settings of this server
config = load_config()
