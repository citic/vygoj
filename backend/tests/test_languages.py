""" Run the scenarios of cases/ in every programming language of the backend. Each folder of cases/
is a scenario: a case.json and the solution in each language that it applies to, so adding a
scenario or a language needs no Python code. case.json has the fields:

- description: what the solution does
- problem: fields of the problem, e.g. tests and maxDuration. The tests add the language of the
  solution and the output size that the frontend sends
- files (optional): for each language, the names of the files of its solution, the main one
  first. By default, the solution of a language is its main file with the default name, e.g.
  solution.c, and the scenario does not apply to languages without it
- expect: the fields that the ExecutionResult must have; tests has the fields of each test case
  result, in order. status and numbers must be equal; other texts are regular expressions that
  must be found in the field, e.g. "^Exit code 3$"
- xfail (optional): for each language, why the scenario fails in it, a known weakness of the
  backend. The test fails when the scenario passes, so the weakness is removed from the file
  when it is fixed
"""
import json
import pathlib
import re

import pytest
import vyg

import execution

CASES = pathlib.Path(__file__).parent / 'cases'

def scenarios() -> list:
    """ Return the parameters of each scenario and language that has a solution in cases/ """
    params = []
    for folder in sorted(path for path in CASES.iterdir() if path.is_dir()):
        case = json.loads((folder / 'case.json').read_text(encoding='utf-8'))
        for language, default in execution.LANGUAGE_DEFAULTS.items():
            names = case.get('files', {}).get(language, [default.source_file])
            if not (folder / names[0]).is_file():
                continue
            reason = case.get('xfail', {}).get(language)
            params.append(pytest.param(folder, case, language, names,
                id=f'{folder.name}-{language}',
                marks=[pytest.mark.xfail(reason=reason)] if reason else []))
    return params

def check_fields(actual, expected:dict, where:str):
    """ Check that the object has the expected fields, as case.json describes them """
    for field, value in expected.items():
        if field == 'tests':
            check_tests(actual.results, value, where)
            continue
        got = getattr(actual, field)
        if isinstance(value, str) and field != 'status':
            assert re.search(value, got), f'{where}{field} {got!r} does not match {value!r}'
        else:
            assert got == value, f'{where}{field} is {got!r}, expected {value!r}'

def check_tests(results:list, expected:list, where:str):
    """ Check the result of each test case against its expected fields """
    assert len(results) == len(expected), f'{where}{len(results)} test case results'
    for index, (result, fields) in enumerate(zip(results, expected)):
        check_fields(result, fields, f'{where}test case {index + 1}: ')

@pytest.mark.parametrize('folder, case, language, names', scenarios())
def test_scenario(judge, folder:pathlib.Path, case:dict, language:str, names:list):
    """ The solution of the scenario in the language gets the expected result """
    files = {name: (folder / name).read_text(encoding='utf-8') for name in names}
    result = judge(files, language, **case['problem'])
    # pytest shows the output of a failed test, so the whole result helps to find why
    print(vyg.to_json(result))
    check_fields(result, case['expect'], '')

def test_every_language_has_a_scenario():
    """ A new language of the backend gets the scenarios of cases/ in its language """
    languages = {values[2] for values in (param.values for param in scenarios())}
    assert languages == set(execution.LANGUAGE_DEFAULTS)

def test_scenarios_expect_known_statuses():
    """ case.json files use the values of vyg.Status """
    for param in scenarios():
        case = param.values[1]
        statuses = [case['expect']['status']] + [test.get('status', 'passed')
            for test in case['expect'].get('tests', [])]
        for status in statuses:
            assert vyg.Status(status)
