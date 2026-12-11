""" The texts of the warnings about the files of the materials of a course (problems and pages),
which their pages show to the professor of the course (vyg.Material.add_warning()) """
from flask_babel import lazy_gettext

import vyg

# Text of each warning about the files of a problem (problem_loader.py, and its configuration file,
# problem_config.py) or of a page (page_loader.py), shown to the professor of the course. Their
# parameters are the name of the file, the field, the number of the test case, the kind of value
# expected, or the error found
WARNING_TEXTS = {
    'big_test': lazy_gettext('The test case %(test)s has more than %(size)s bytes, which slows '
        'down the runs and the page of the problem: prefer smaller test cases'),
    'fixed_field': lazy_gettext('%(file)s: ignored the field %(field)s, which the course sets'),
    'invalid_field': lazy_gettext('%(file)s: ignored the field %(field)s, which must be '
        '%(kind)s'),
    'initial_code_too_big': lazy_gettext('The initial code has more than %(size)s bytes, so nobody '
        'can run the problem'),
    'invalid_file': lazy_gettext('%(file)s is not valid, so it was ignored: %(error)s'),
    'invalid_name': lazy_gettext('The name %(name)s must have up to 64 letters without accents, '
        'digits, _, +, or -, so nobody can run the problem'),
    'invalid_page_name': lazy_gettext('The name %(name)s of the page must have up to 64 letters '
        'without accents, digits, _, +, or -: rename its file, or set its name in the '
        'configuration file of the course'),
    'invalid_test': lazy_gettext('%(file)s: ignored the test case %(test)s of tests, which must '
        'be an object'),
    'invalid_test_field': lazy_gettext('%(file)s: ignored the field %(field)s of the test case '
        '%(test)s, which must be %(kind)s'),
    'invalid_test_key': lazy_gettext('%(file)s: ignored %(test)s of tests, which must be default '
        'or numbers of test cases, e.g. "004" or "2,4,10:15,20:"'),
    'long_args': lazy_gettext('The arguments of the test case %(test)s have more than %(size)s '
        'bytes, so nobody can run the problem'),
    'long_initial_code': lazy_gettext('The file %(file)s of the initial code of %(language)s has '
        'more than %(size)s bytes, the most of a file of a solution, so nobody can run the '
        'problem'),
    'missing_output': lazy_gettext('%(file)s has no output file in the tests folder, so its test '
        'case was skipped'),
    'missing_page_file': lazy_gettext('%(file)s does not exist, so the page is empty'),
    'no_common_language': lazy_gettext('%(file)s: none of the languages of the problem is a '
        'language of the course, so it has the ones of the course: %(languages)s'),
    'no_page_file': lazy_gettext('The entry of the page in the configuration file of the course '
        'has no file, so the page is empty'),
    'not_object': lazy_gettext('%(file)s must be an object of fields, so it was ignored'),
    'not_utf8': lazy_gettext('%(file)s is not in UTF-8, so its invalid characters were replaced: '
        'save it in UTF-8'),
    'page_failed': lazy_gettext('%(file)s could not be converted to HTML, so the page is empty: '
        'check that it is valid Asciidoc in UTF-8'),
    'page_out_of_repo': lazy_gettext('%(file)s is out of the course repository, so the page is '
        'empty'),
    'required_solution_tests': lazy_gettext('%(file)s: minSolutionTests is more than the '
        '%(count)s test cases that students may write, so they must write %(count)s'),
    'several_main_files': lazy_gettext('The initial code of %(language)s has several files that '
        'may be the main one, the one that runs, so it is %(file)s, the first by name: name the '
        'main file %(main)s, or write the entry point of the program (e.g. main) in only one of '
        'them'),
    'solution_tests_without_tests': lazy_gettext('%(file)s: ignored minSolutionTests, because '
        'students write test cases only in problems with test cases'),
    'skipped_initial_file': lazy_gettext('Students do not get %(file)s of the initial code: '
        'solutions have only the files that their language takes (e.g. .c and .h in C, and one '
        '.ale file in Alecci), named with letters without accents, digits, _, and -, and no '
        'folders'),
    'symbolic_link': lazy_gettext('%(file)s is a symbolic link, so it was ignored: commit the '
        'file instead'),
    'statement_failed': lazy_gettext('%(file)s could not be converted to HTML, so the problem has '
        'no statement: check that it is valid Asciidoc in UTF-8'),
    'tests_too_big': lazy_gettext('The test cases have more than %(size)s bytes together, so '
        'nobody can run the problem'),
    'too_big': lazy_gettext('%(file)s is larger than %(size)s bytes, so it was ignored'),
    'too_many_initial_entries': lazy_gettext('The initial folder has more than %(count)s files, '
        'so nobody can run the problem'),
    'too_many_initial_files': lazy_gettext('The initial code of %(language)s has more than '
        '%(count)s files, the most of a solution, so nobody can run the problem'),
    'too_many_solution_tests': lazy_gettext('%(file)s: maxSolutionTests is more than the '
        '%(count)s test cases that students may write in the judge, so they may write %(count)s'),
    'too_many_tests': lazy_gettext('The problem has more than %(count)s test cases, so nobody can '
        'run it'),
    'unknown_languages': lazy_gettext('%(file)s: ignored the languages %(languages)s, which VygOJ '
        'does not have'),
    'unknown_page_format': lazy_gettext('%(file)s is not AsciiDoc (.adoc), Markdown (.md), nor '
        'HTML (.html), so the page is empty'),
    'unknown_test': lazy_gettext('%(file)s: ignored %(test)s of tests: no input file of the tests '
        'folder has its numbers'),
}

# Kinds of values that the warnings of WARNING_TEXTS expect
KIND_TEXTS = {
    'count': lazy_gettext('an integer from 0'),
    'date': lazy_gettext('a text or a number of weeks'),
    'flag': lazy_gettext('true or false'),
    'initial_code': lazy_gettext('an object with the files of each language, an object of names '
        'and codes, named as the files of its solutions'),
    'integer': lazy_gettext('an integer'),
    'none_lines': lazy_gettext('"none" or "lines"'),
    'number': lazy_gettext('a number'),
    'overdue_policy': lazy_gettext('"hidden", "disabled", or "half"'),
    # The range of MAX_POINTS of vyg
    'points': lazy_gettext('a number from -1000000 to 1000000'),
    'positive_count': lazy_gettext('an integer from 1'),
    'positive_points': lazy_gettext('a number more than 0, up to 1000000'),
    'tests': lazy_gettext('a list of test cases or an object of settings'),
    'text': lazy_gettext('a text'),
    'texts': lazy_gettext('a list of texts'),
    'threads': lazy_gettext('an integer or "stdin"'),
    'words': lazy_gettext('a text or a list of texts'),
}

def warning_texts(material: vyg.Material) -> list:
    """ Return the texts of the warnings of the material, in the language of the user """
    texts = []
    for code, params in material.get_warnings():
        params = dict(params)
        if 'kind' in params:
            params['kind'] = str(KIND_TEXTS.get(params['kind'], params['kind']))
        texts.append(str(WARNING_TEXTS[code]) % params)
    return texts
