""" Parts of the frontend that must agree with others: the shared model of vyg and its copy for the
browser in static/js/vyg.js (root CLAUDE.md), the languages of VygOJ and their default code, and
the catalogs of translations with the texts of the interface, and the limits that scripts
tell """
import ast
import os
import re
import subprocess
import sys

import flask
import pytest
from babel.messages.pofile import read_po

import conftest
import vyg
from vyg.utils import SOLUTION_FILE_PATTERN
from config_file import MAX_SIZE
from courses.course_config import MAX_INCLUDES
from courses.material_points import GRADE_LEVELS, UNATTEMPTED
from problems.problem_loader import ProblemLoader
from repos.student_repo import solution_extensions
from reports import BACKEND_LIMITS

FRONTEND_FOLDER = os.path.dirname(conftest.SOURCE_FOLDER)
VYG_JS = os.path.join(FRONTEND_FOLDER, 'static', 'js', 'vyg.js')
TRANSLATIONS_FOLDER = os.path.join(FRONTEND_FOLDER, 'translations')
BACKEND_DEFAULTS = os.path.join(os.path.dirname(FRONTEND_FOLDER), 'backend', 'config',
    'defaults.py')

def js_object(name: str, path: str = VYG_JS) -> dict:
    """ Return the object literal of a constant of a script (vyg.js by default), e.g. MAIN_FILES, as
    a dictionary """
    with open(path, encoding='utf-8') as file:
        code = file.read()
    match = re.search(rf'(?:export )?const {name} = (?:new Enum\()?(\{{.*?\}})', code, re.DOTALL)
    assert match, f'{os.path.basename(path)} has no {name}'
    # The keys of a JavaScript object without quotes become strings of Python
    literal = re.sub(r'^(\s*)([A-Za-z_]\w*):', r"\1'\2':", match[1], flags=re.MULTILINE)
    return ast.literal_eval(literal.replace('[]', '()'))

def js_number(name: str) -> int:
    """ Return the value of a numeric constant of vyg.js, which may multiply numbers """
    with open(VYG_JS, encoding='utf-8') as file:
        match = re.search(rf'const {name} = ([0-9 *]+);', file.read())
    assert match, f'vyg.js has no {name}'
    return eval(match[1], {}) # pylint: disable=eval-used

# Shared model -------------------------------------------------------------------------------------

def test_status_values():
    """ The browser knows every Status of the judge """
    assert js_object('Status') == { status.name: status.value for status in vyg.Status }

def test_limits_of_solutions():
    """ The browser checks the files of a solution as the frontend and the backend: the most
    threads and the extensions of each language of vyg. Their sizes are settings of config.py,
    which the page receives """
    assert js_number('MAX_THREADS') == vyg.MAX_THREADS
    assert { language: tuple(extensions) for language, extensions in
        js_object('SOLUTION_EXTENSIONS').items() } == vyg.SOLUTION_EXTENSIONS
    with open(VYG_JS, encoding='utf-8') as file:
        js_pattern = re.search(r'SOLUTION_FILE_PATTERN = /\^(.*)\$/;', file.read())[1]
    assert js_pattern == SOLUTION_FILE_PATTERN.pattern

def test_levels_of_the_grades():
    """ The browser colors the grades with the same levels as the server """
    path = os.path.join(FRONTEND_FOLDER, 'static', 'js', 'progress.js')
    assert js_object('GRADE_LEVELS', path) == GRADE_LEVELS
    with open(path, encoding='utf-8') as file:
        assert f"export const UNATTEMPTED = '{UNATTEMPTED}';" in file.read()

def test_limits_of_the_backends():
    """ The default limits of the runs of the backends (backend/config/defaults.py) are the default
    settings of the frontend that they bound, so a new installation has no reports of its
    backends """
    backend = flask.Config(os.path.dirname(BACKEND_DEFAULTS))
    backend.from_pyfile(BACKEND_DEFAULTS)
    defaults = conftest.app.config
    assert { setting: defaults[setting] for setting in BACKEND_LIMITS } == {
        setting: backend[limit] for setting, limit in BACKEND_LIMITS.items() }

def test_limits_of_the_includes():
    """ The page of the repos of a professor tells the limits of the files that the catalog of a
    repo includes (#222) """
    with open(os.path.join(FRONTEND_FOLDER, 'static', 'js', 'user', 'repos.js'),
            encoding='utf-8') as file:
        code = file.read()
    assert f'includes up to {MAX_INCLUDES} files' in code
    assert MAX_SIZE == 1024 * 1024 and 'exceed 1 MiB together' in code

def test_main_files_have_the_extension_of_their_language():
    """ The default main file of each language has its extension, as the default code """
    main_files = js_object('MAIN_FILES')
    for language, name in main_files.items():
        assert name.rpartition('.')[2] == vyg.EXTENSION_LANGUAGES[language]
    assert set(main_files) == set(vyg.SOLUTION_EXTENSIONS)

def test_every_language_is_supported():
    """ Every language of VygOJ, which a problem without languages enables, has default code, a
    main file and extensions in the browser, and extensions in the student repo """
    main_files = js_object('MAIN_FILES')
    default_code = ProblemLoader.default_code()
    for language in vyg.LANGUAGE_EXTENSIONS.values():
        assert language in default_code, language
        assert language in main_files, language
        assert language in vyg.SOLUTION_EXTENSIONS, language
        assert solution_extensions(language), language

def test_languages_of_the_editor():
    """ The code editor knows every language of VygOJ, by its name or extension in lowercase, as
    configuration files may write it (#182) """
    problem_js = os.path.join(FRONTEND_FOLDER, 'static', 'js', 'problem', 'problem.js')
    assert set(js_object('monacoLanguageFor', problem_js)) == set(vyg.LANGUAGE_NAMES)

# Translations -------------------------------------------------------------------------------------

def catalogs() -> list:
    """ Return the paths of the catalogs of translations, one per language but English """
    return sorted(os.path.join(TRANSLATIONS_FOLDER, language, 'LC_MESSAGES', 'messages.po')
        for language in os.listdir(TRANSLATIONS_FOLDER)
        if os.path.isdir(os.path.join(TRANSLATIONS_FOLDER, language)))

PLACEHOLDER = re.compile(r'%\((\w+)\)[sd]')

@pytest.mark.parametrize('path', catalogs(), ids=lambda path: path.split(os.sep)[-3])
def test_translations_keep_their_placeholders(path):
    """ A translation has the placeholders of its text, otherwise showing it fails, and no
    translation is fuzzy (pybabel compile skips them) """
    with open(path, 'rb') as file:
        catalog = read_po(file)
    for message in catalog:
        if not message.id or not message.string:
            continue
        ids = message.id if isinstance(message.id, tuple) else (message.id,)
        strings = message.string if isinstance(message.string, tuple) else (message.string,)
        expected = set(PLACEHOLDER.findall(' '.join(ids)))
        for string in strings:
            if string:
                assert set(PLACEHOLDER.findall(string)) <= expected | {'num'}, message.id
                assert expected - {'num'} <= set(PLACEHOLDER.findall(string)), message.id
        assert not message.fuzzy, message.id

@pytest.mark.parametrize('path', catalogs(), ids=lambda path: path.split(os.sep)[-3])
def test_every_text_is_translated(path, tmp_path):
    """ Every text of the interface marked to be translated has a translation in each catalog,
    so make update-translations was run and the new texts were translated """
    template = tmp_path / 'messages.pot'
    process = subprocess.run([sys.executable, '-m', 'babel.messages.frontend', 'extract', '-F',
        'babel.cfg', '-k', 'lazy_gettext', '-k', 'lazy_ngettext:1,2', '-o', str(template),
        '--no-location', '--sort-output', '.'], cwd=FRONTEND_FOLDER, capture_output=True,
        text=True, timeout=120, check=False)
    assert process.returncode == 0, process.stderr
    with open(template, 'rb') as file:
        texts = { message.id if isinstance(message.id, str) else message.id[0]
            for message in read_po(file) if message.id }
    with open(path, 'rb') as file:
        catalog = read_po(file)
    translated = { message.id if isinstance(message.id, str) else message.id[0]
        for message in catalog if message.id and all(message.string if isinstance(
            message.string, tuple) else [message.string]) }
    missing = sorted(texts - translated)
    assert not missing, f'{len(missing)} texts without translation: {missing[:10]}'
