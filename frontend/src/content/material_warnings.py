""" The texts of the warnings about the files of the materials of a course (problems and pages),
which their pages show to the professor of the course (vyg.Material.add_warning()) """
from flask_babel import lazy_gettext

import vyg

# Text of each warning about the files of a problem (problem_loader.py, and its configuration file,
# problem_config.py) or of a page (page_loader.py, and its questions, question_reader.py), shown to
# the professor of the course. Their parameters are the name of the file, the field, the number of
# the test case or of the bank of questions (from 1), the id of the question, the kind of value
# expected, the error found, or a limit (size, seconds)
WARNING_TEXTS = {
    'big_test': lazy_gettext('The test case %(test)s has more than %(size)s bytes, which slows '
        'down the runs and the page of the problem: prefer smaller test cases'),
    'choice_answers': lazy_gettext('The question %(question)s was left out: each list of options '
        'must have exactly one right option, marked (x)'),
    'choose_too_large': lazy_gettext('The bank of questions %(bank)s chooses %(choose)s questions, '
        'but it has %(count)s valid ones, so each student gets all of them'),
    'conversion_memory': lazy_gettext('%(file)s was not converted to HTML, so it is empty: '
        'asciidoctor needs more than %(size)s bytes of memory for it. Check that its include:: '
        'and attributes do not repeat a text too many times'),
    'formatted_field_text': lazy_gettext('The question %(question)s was left out: the text '
        '%(text)s of a field has the format of AsciiDoc, e.g. __init__ in italics: write it '
        'between + signs, e.g. text:[+__init__+]'),
    'empty_bank': lazy_gettext('The bank of questions %(bank)s has no valid questions, so it was '
        'left out: start each question with a block with an id, e.g. [[cursor_count]]'),
    'fixed_field': lazy_gettext('%(file)s: ignored the field %(field)s, which the course sets'),
    'initial_code_too_big': lazy_gettext('The initial code has more than %(size)s bytes, so nobody '
        'can run the problem'),
    'invalid_bank_attribute': lazy_gettext('The bank of questions %(bank)s: ignored '
        '%(name)s=%(value)s, which must be %(kind)s'),
    'invalid_field': lazy_gettext('%(file)s: ignored the field %(field)s, which must be '
        '%(kind)s'),
    'invalid_file': lazy_gettext('%(file)s is not valid, so it was ignored: %(error)s'),
    'invalid_name': lazy_gettext('The name %(name)s must have up to 64 letters without accents, '
        'digits, _, +, or -, so nobody can run the problem'),
    'invalid_page_name': lazy_gettext('The name %(name)s of the page must have up to 64 letters '
        'without accents, digits, _, +, or -: rename its file, or set its name in the '
        'configuration file of the course'),
    'invalid_question_id': lazy_gettext('The question %(question)s was left out: its id must have '
        'up to 64 letters without accents, digits, _, +, or -'),
    'invalid_test': lazy_gettext('%(file)s: ignored the test case %(test)s of tests, which must '
        'be an object'),
    'invalid_test_field': lazy_gettext('%(file)s: ignored the field %(field)s of the test case '
        '%(test)s, which must be %(kind)s'),
    'invalid_test_key': lazy_gettext('%(file)s: ignored %(test)s of tests, which must be default '
        'or numbers of test cases, e.g. "004" or "2,4,10:15,20:"'),
    'invalid_field_attribute': lazy_gettext('The question %(question)s: ignored '
        '%(name)s=%(value)s of a field, which must be %(kind)s'),
    'invalid_number_field': lazy_gettext('The question %(question)s was left out: its field '
        'number:[%(values)s] must have up to 20 numbers or ranges separated by commas, e.g. '
        'number:[8], number:[4:5,8], number:[-1.5:2.5], or number:[0:]'),
    'invalid_text_field': lazy_gettext('The question %(question)s was left out: each text field '
        'must have 1 to 20 texts of up to 200 characters, separated by commas, e.g. '
        'text:[rewind,fseek]'),
    'invalid_variable_name': lazy_gettext('The question %(question)s was left out: the name '
        '%(name)s of a list of options or a field must have up to 64 letters without accents, '
        'digits, _, +, or -'),
    'long_args': lazy_gettext('The arguments of the test case %(test)s have more than %(size)s '
        'bytes, so nobody can run the problem'),
    'long_initial_code': lazy_gettext('The file %(file)s of the initial code of %(language)s has '
        'more than %(size)s bytes, the most of a file of a solution, so nobody can run the '
        'problem'),
    'large_conversion': lazy_gettext('%(file)s was not converted to HTML, so it is empty: its '
        'HTML, with the files that it includes, would be larger than %(size)s bytes'),
    'misplaced_field': lazy_gettext('The question %(question)s was left out: one of its fields '
        'is not in its text, e.g. it is in a footnote or in an attribute'),
    'missing_output': lazy_gettext('%(file)s has no output file in the tests folder, so its test '
        'case was skipped'),
    'missing_page_file': lazy_gettext('%(file)s does not exist, so the page is empty'),
    'nested_banks': lazy_gettext('Removed the banks of questions inside other banks '
        '(%(count)s): close each bank before the next one'),
    'no_common_language': lazy_gettext('%(file)s: none of the languages of the problem is a '
        'language of the course, so it has the ones of the course: %(languages)s'),
    'no_page_file': lazy_gettext('The entry of the page in the configuration file of the course '
        'has no file, so the page is empty'),
    'no_variables': lazy_gettext('The question %(question)s was left out: it has nothing to '
        'answer, e.g. a list of options that start with ( ) or (x), or a field such as '
        'number:[8] or text:[rewind]'),
    'not_object': lazy_gettext('%(file)s must be an object of fields, so it was ignored'),
    'not_utf8': lazy_gettext('%(file)s is not in UTF-8, so its invalid characters were replaced: '
        'save it in UTF-8'),
    'page_failed': lazy_gettext('%(file)s could not be converted to HTML, so the page is empty: '
        'check that it is valid Asciidoc in UTF-8'),
    'page_out_of_repo': lazy_gettext('%(file)s is out of the course repository, so the page is '
        'empty'),
    'question_points': lazy_gettext('The question %(question)s: ignored its points, which its bank '
        'sets: put the questions of other points in another bank'),
    'repeated_question': lazy_gettext('The question %(question)s was left out: another question of '
        'the page has its id'),
    'repeated_variable': lazy_gettext('The question %(question)s was left out: it has several '
        'lists of options or fields named %(name)s'),
    'required_solution_tests': lazy_gettext('%(file)s: minSolutionTests is more than the '
        '%(count)s test cases that students may write, so they must write %(count)s'),
    'several_main_files': lazy_gettext('The initial code of %(language)s has several files that '
        'may be the main one, the one that runs, so it is %(file)s, the first by name: name the '
        'main file %(main)s, or write the entry point of the program (e.g. main) in only one of '
        'them'),
    'skipped_initial_file': lazy_gettext('Students do not get %(file)s of the initial code: '
        'solutions have only the files that their language takes (e.g. .c and .h in C, and one '
        '.ale file in Alecci), named with letters without accents, digits, _, and -, and no '
        'folders'),
    'slow_conversion': lazy_gettext('%(file)s was not converted to HTML, so it is empty: '
        'asciidoctor takes more than %(seconds)s seconds for it. Check that its include:: and '
        'attributes do not repeat a text too many times'),
    'stray_fields': lazy_gettext('Removed the fields out of the text of the questions '
        '(%(count)s): write number:[...] and text:[...] in the text of a question, not in its '
        'options nor in its explanations'),
    'solution_tests_without_tests': lazy_gettext('%(file)s: ignored minSolutionTests, because '
        'students write test cases only in problems with test cases'),
    'statement_failed': lazy_gettext('%(file)s could not be converted to HTML, so the problem has '
        'no statement: check that it is valid Asciidoc in UTF-8'),
    'symbolic_link': lazy_gettext('%(file)s is a symbolic link, so it was ignored: commit the '
        'file instead'),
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
    'unknown_field_attribute': lazy_gettext('The question %(question)s: ignored '
        '%(name)s=%(value)s of a field: write the texts that have commas or = between quotes, '
        'e.g. text:["x=1"]'),
    'unknown_test': lazy_gettext('%(file)s: ignored %(test)s of tests: no input file of the tests '
        'folder has its numbers'),
    'unmarked_options': lazy_gettext('The question %(question)s was left out: every option of its '
        'list must start with ( ) or (x)'),
    'unnamed_variables': lazy_gettext('The question %(question)s was left out: it has several '
        'lists of options or fields, so each one needs a name, e.g. [name=moves] on the line '
        'before a list, or number:[8,name=after] in a field'),
}

# Kinds of values that the warnings of WARNING_TEXTS expect
KIND_TEXTS = {
    # MAX_ATTEMPTS of pages/question_reader.py
    'attempts': lazy_gettext('an integer from 1 to 10'),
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
    # The similarity of a text field of pages/question_reader.py
    'similarity': lazy_gettext('a percentage from 1 to 100, e.g. 80%'),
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
