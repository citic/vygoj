""" The texts of the warnings about the files of the materials of a course (problems and pages),
which their pages show to the professor of the course (vyg.Material.add_warning()) """
from flask_babel import lazy_gettext

import vyg

# Text of each warning about the files of a problem (problem_loader.py, its configuration file,
# problem_config.py, also where it was given and the courses that it suits, and the fields that the
# entries of its course and sections in the configuration file of the course set for it,
# check_defaults() of problem_config.py) or of a page (page_loader.py, and its questions,
# question_reader.py), shown to the professor of the course, of the changes of a page that affect
# the answers of the sections that show another version of it (page_changes.py), and of the concept
# map of the course and the concepts that a problem or page cites (courses/concept_map.py). Their
# parameters are the name of the file, the field, the number of the test case, of the bank of
# questions, or of the item of a list (from 1), the id of the question, its item (question.item),
# the kind of value expected, the error found, a limit (size, seconds), the numbers of the sections,
# the name of the course or section that set a field for its problems (material), the evaluations
# where a problem was given, the courses that it suits and the one that uses it (courses, course),
# the code of a concept and the topic, concept, or map where it is (place), the key of a course, the
# reason why a file was not included (INCLUDE_TEXTS), or the addresses of images, videos, or audio,
# and the media servers of MEDIA_HOSTS (urls, hosts)
WARNING_TEXTS = {
    'anonymous_without_survey': lazy_gettext('The bank of questions %(bank)s: ignored '
        'the option anonymous, which only surveys take, e.g. [questions%%survey%%anonymous]'),
    'answer_changed': lazy_gettext('In %(sections)s, the item %(item)s has another answer: '
        'after an update, the answers already given keep their scores, and the next ones are '
        'graded with the answer of this version'),
    'big_test': lazy_gettext('The test case %(test)s has more than %(size)s bytes, which slows '
        'down the runs and the page of the problem: prefer smaller test cases'),
    'choice_answers': lazy_gettext('The question %(question)s was left out: each list of options '
        'must have exactly one right option, marked (x)'),
    'choose_too_large': lazy_gettext('The bank of questions %(bank)s chooses %(choose)s questions, '
        'but it has %(count)s valid ones, so each student gets all of them'),
    'concept_map_include': lazy_gettext('The course has no concept map, because %(file)s could '
        'not be included: %(reason)s'),
    'conversion_memory': lazy_gettext('%(file)s was not converted to HTML, so it is empty: '
        'asciidoctor needs more than %(size)s bytes of memory for it. Check that its include:: '
        'and attributes do not repeat a text too many times'),
    'deep_topics': lazy_gettext('The concept map has topics more than %(count)s '
        'levels deep, so it ignored the deeper ones'),
    'empty_bank': lazy_gettext('The bank of questions %(bank)s has no valid questions, so it was '
        'left out: start each question with a block with an id, e.g. [[cursor_count]]'),
    'exposed': lazy_gettext('This problem was already given in %(evaluations)s, so students may '
        'have its statement and solutions. It may be an exercise, but avoid it in an exam or '
        'another evaluation'),
    'external_media': lazy_gettext('Not shown: %(urls)s. Images, videos, audio, and subtitles must '
        'be files of the course repository, because this site allows no media servers: its '
        'administrator may allow them in the MEDIA_HOSTS setting'),
    'fixed_field': lazy_gettext('%(file)s: ignored the field %(field)s, which the course sets'),
    'formatted_field_text': lazy_gettext('The question %(question)s was left out: the text '
        '%(text)s of a field has the format of AsciiDoc, e.g. __init__ in italics: write it '
        'between + signs, e.g. text:[+__init__+]'),
    'initial_code_too_big': lazy_gettext('The initial code has more than %(size)s bytes, so nobody '
        'can run the problem'),
    'invalid_bank_attribute': lazy_gettext('The bank of questions %(bank)s: ignored '
        '%(name)s=%(value)s, which must be %(kind)s'),
    'invalid_concept_code': lazy_gettext('The concept map: ignored %(code)s in %(place)s: '
        'the code of a topic or concept must have up to 64 letters without accents, digits, _, '
        '+, or -'),
    'invalid_concept_map': lazy_gettext('The configuration file of the course: ignored '
        'concept_map, which must be an object of topics by their code, or the include of the file '
        'that has it, e.g. {include: courses/progra1-concepts.yaml}'),
    'invalid_concept_map_field': lazy_gettext('The concept map: ignored the field %(field)s of '
        '%(place)s, which must be %(kind)s'),
    'invalid_default': lazy_gettext('The configuration file of the course: ignored the field '
        '%(field)s of %(material)s for its problems, which must be %(kind)s'),
    'invalid_default_tests': lazy_gettext('The configuration file of the course: ignored the '
        'fields of tests of %(material)s other than default, and the ones of default other than '
        'points, hidden, min_threads, max_threads, min_duration, and max_duration, the ones that '
        'the problems inside it take'),
    'invalid_entry_concepts': lazy_gettext('The configuration file of the course: ignored the '
        'concepts of %(material)s, which must be %(kind)s'),
    'invalid_entry_field': lazy_gettext('The configuration file of the course: ignored the field '
        '%(field)s of %(material)s, which must be %(kind)s'),
    'invalid_field': lazy_gettext('%(file)s: ignored the field %(field)s, which must be '
        '%(kind)s'),
    'invalid_field_attribute': lazy_gettext('The question %(question)s: ignored '
        '%(name)s=%(value)s of a field, which must be %(kind)s'),
    'invalid_file': lazy_gettext('%(file)s is not valid, so it was ignored: %(error)s'),
    'invalid_item_name': lazy_gettext('The question %(question)s was left out: the name '
        '%(name)s of an item must have up to 64 letters without accents, digits, _, +, or -'),
    'invalid_locales': lazy_gettext('The configuration file of the course: ignored locales, which '
        'must be a list of up to %(count)s different languages of the texts of the course, by '
        'their codes of two letters, the main one first, e.g. [es, en]'),
    'invalid_media_url': lazy_gettext('The configuration file of the course: ignored the media_url '
        'of %(material)s, which must be an https:// address, or a path relative to the media_url '
        'of the course or section that contains it, without ? nor #, of up to %(size)s characters '
        'with it'),
    'invalid_name': lazy_gettext('The name %(name)s must have up to 64 letters without accents, '
        'digits, _, +, or -, so nobody can run the problem'),
    'invalid_number_field': lazy_gettext('The question %(question)s was left out: its field '
        'number:[%(values)s] must have up to 20 numbers or ranges separated by commas, e.g. '
        'number:[8], number:[4:5,8], number:[-1.5:2.5], or number:[0:]'),
    'invalid_page_concepts': lazy_gettext('%(file)s: ignored its attribute :concepts:, which '
        'must have up to 32 codes of concepts separated by commas or spaces, e.g. :concepts: '
        'loop, condition'),
    'invalid_page_name': lazy_gettext('The name %(name)s of the page must have up to 64 letters '
        'without accents, digits, _, +, or -: rename its file, or set its name in the '
        'configuration file of the course'),
    'invalid_question_id': lazy_gettext('The question %(question)s was left out: its id must have '
        'up to 64 letters without accents, digits, _, +, or -'),
    'invalid_reassess': lazy_gettext('The concept map: ignored the item %(number)s of reassess '
        'of %(place)s, which must be the code of a concept, alone or with its weight, depends_on, '
        'or is_a, e.g. loop or {loop: {weight: 0.5}}: check its indentation'),
    'invalid_test': lazy_gettext('%(file)s: ignored the test case %(test)s of tests, which must '
        'be an object'),
    'invalid_test_field': lazy_gettext('%(file)s: ignored the field %(field)s of the test case '
        '%(test)s, which must be %(kind)s'),
    'invalid_test_key': lazy_gettext('%(file)s: ignored %(test)s of tests, which must be default '
        'or numbers of test cases, e.g. "004" or "2,4,10:15,20:"'),
    'invalid_text_field': lazy_gettext('The question %(question)s was left out: each text field '
        'must have 1 to 20 texts of up to 200 characters, separated by commas, e.g. '
        'text:[rewind,fseek]'),
    'item_kind_changed': lazy_gettext('In %(sections)s, the item %(item)s is of another '
        'kind, e.g. a list of options instead of a field: after an update, the answers of the '
        'students will not fit it'),
    'item_removed': lazy_gettext('In %(sections)s, students answered the item %(item)s, '
        'which this version of the page does not have: after an update, those answers will not be '
        'shown nor counted'),
    'item_text_changed': lazy_gettext('In %(sections)s, the item %(item)s, named by its '
        'position, has another text: if you moved the items of its matrix, the answers of the '
        'students will mix after an update. Name the items by their text instead, e.g. [[read]] '
        'at their end'),
    'large_conversion': lazy_gettext('%(file)s was not converted to HTML, so it is empty: its '
        'HTML, with the files that it includes, would be larger than %(size)s bytes'),
    'large_matrix': lazy_gettext('The question %(question)s was left out: a matrix may have '
        'up to %(items)s items and %(categories)s categories'),
    'long_args': lazy_gettext('The arguments of the test case %(test)s have more than %(size)s '
        'bytes, so nobody can run the problem'),
    'long_initial_code': lazy_gettext('The file %(file)s of the initial code of %(language)s has '
        'more than %(size)s bytes, the most of a file of a solution, so nobody can run the '
        'problem'),
    'matrix_answers': lazy_gettext('The question %(question)s was left out: each item of its '
        'matrix must start with the position of its right category, e.g. (2) for the second one'),
    'matrix_categories': lazy_gettext('The question %(question)s was left out: a list of '
        'items needs its categories right before it, a list of options that start with ( ), '
        'without (x)'),
    'media_not_allowed': lazy_gettext('Not shown: %(urls)s. Images, videos, and audio must be '
        'files of the course repository, or https:// addresses of the media servers that this '
        'site allows (%(hosts)s), and subtitles must be files of the course repository'),
    'misplaced_field': lazy_gettext('The question %(question)s was left out: one of its fields '
        'is not in its text, e.g. it is in a footnote or in an attribute'),
    'missing_output': lazy_gettext('%(file)s has no output file in the tests folder, so its test '
        'case was skipped'),
    'missing_page_file': lazy_gettext('%(file)s does not exist, so the page is empty'),
    'more_concept_map_warnings': lazy_gettext('The concept map has %(count)s more '
        'warnings, not shown: fix the ones above first'),
    'nested_banks': lazy_gettext('Removed the banks of questions inside other banks '
        '(%(count)s): close each bank before the next one'),
    'nested_concept_map_include': lazy_gettext('The concept map: ignored include: the file of a '
        'map cannot include others, and none of its topics may have that code, unless it is '
        'inside another one'),
    'nested_items': lazy_gettext('The question %(question)s was left out: an item of its '
        'matrix has a list inside it: start all of its items with the same mark, e.g. -, ., or '
        '1., 2., 3., since AsciiDoc nests the items of another mark in the item before them'),
    'no_common_language': lazy_gettext('%(file)s: the students do not see this problem, because '
        'its languages (%(languages)s) and the ones of the course (%(course_languages)s) have none '
        'in common. If its test cases work in a language of the course, add it to the file of the '
        'problem, or else set languages in the entry of the problem in the configuration file of '
        'the course'),
    'no_items': lazy_gettext('The question %(question)s was left out: it has nothing to '
        'answer, e.g. a list of options that start with ( ) or (x), or a field such as '
        'number:[8] or text:[rewind]'),
    'no_page_file': lazy_gettext('The entry of the page in the configuration file of the course '
        'has no file, so the page is empty'),
    'not_object': lazy_gettext('%(file)s must be an object of fields, so it was ignored'),
    'not_utf8': lazy_gettext('%(file)s is not in UTF-8, so its invalid characters were replaced: '
        'save it in UTF-8'),
    'options_changed': lazy_gettext('In %(sections)s, the options %(positions)s of the item '
        '%(item)s have other texts: if you only fixed them, nothing changes, but if they are other '
        'options, the answers of the students will change their meaning after an update'),
    'options_removed': lazy_gettext('In %(sections)s, the item %(item)s has more options than '
        'in this version: after an update, the answers of the students to the options that this '
        'version does not have will point to other options or to none'),
    'options_reordered': lazy_gettext('In %(sections)s, the options of the item %(item)s are '
        'in another order: after an update, the answers of the students will point to other '
        'options'),
    'page_failed': lazy_gettext('%(file)s could not be converted to HTML, so the page is empty: '
        'check that it is valid Asciidoc in UTF-8'),
    'page_out_of_repo': lazy_gettext('%(file)s is out of the course repository, so the page is '
        'empty'),
    'page_removed': lazy_gettext('In %(sections)s, students answered the questions of this '
        'page, which the last version of the course does not have: after an update, those '
        'answers will not be shown nor counted'),
    'question_points': lazy_gettext('The question %(question)s: ignored its points, which its bank '
        'sets: put the questions of other points in another bank'),
    'question_removed': lazy_gettext('In %(sections)s, students answered the question '
        '%(question)s, which this version of the page does not have: after an update, those '
        'answers will not be shown nor counted'),
    'relation_cycle': lazy_gettext('The concept map: the relations %(type)s make a cycle '
        'among the concepts %(concepts)s, e.g. a %(type)s b and b %(type)s a: remove one of '
        'them'),
    'repeated_concept': lazy_gettext('The concept map: ignored the concept %(concept)s, which '
        'another topic already has: each concept is in one topic'),
    'repeated_item': lazy_gettext('The question %(question)s was left out: it has several '
        'items named %(name)s'),
    'repeated_question': lazy_gettext('The question %(question)s was left out: another question of '
        'the page has its id'),
    'required_solution_tests': lazy_gettext('%(file)s: min_solution_tests is more than the '
        '%(count)s test cases that students may write, so they must write %(count)s'),
    'several_item_names': lazy_gettext('The question %(question)s was left out: an item of '
        'its matrix has several names: write its name once, at its start or at its end, e.g. '
        '[[read]]'),
    'several_main_files': lazy_gettext('The initial code of %(language)s has several files that '
        'may be the main one, the one that runs, so it is %(file)s, the first by name: name the '
        'main file %(main)s, or write the entry point of the program (e.g. main) in only one of '
        'them'),
    'shared_concept': lazy_gettext('The concept map: this course and the ones that it requires '
        'define the concept %(concept)s more than once: define it in only one of them, and put it '
        'in reassess in the others'),
    'similar_concept': lazy_gettext('The concept %(concept)s is not in the concept map of '
        'the course: did you mean %(similar)s?'),
    'skipped_initial_file': lazy_gettext('Students do not get %(file)s of the initial code: '
        'solutions have only the files that their language takes (e.g. .c and .h in C, and one '
        '.ale file in Alecci), named with letters without accents, digits, _, and -, and no '
        'folders'),
    'relative_media_url': lazy_gettext('The configuration file of the course: ignored the '
        'media_url of %(material)s, which is relative, because neither the course nor the sections '
        'that contain it have a media_url with an https:// address'),
    'slow_conversion': lazy_gettext('%(file)s was not converted to HTML, so it is empty: '
        'asciidoctor takes more than %(seconds)s seconds for it. Check that its include:: and '
        'attributes do not repeat a text too many times'),
    'solution_tests_without_tests': lazy_gettext('%(file)s: ignored min_solution_tests, because '
        'students write test cases only in problems with test cases'),
    'statement_failed': lazy_gettext('%(file)s could not be converted to HTML, so the problem has '
        'no statement: check that it is valid Asciidoc in UTF-8'),
    'stray_fields': lazy_gettext('Removed the fields out of the text of the questions '
        '(%(count)s): write number:[...] and text:[...] in the text of a question, not in its '
        'options, items, nor explanations'),
    'survey_answers': lazy_gettext('The question %(question)s was left out: the questions of '
        'surveys have no right answers, so their options start with ( ), never (x), the items of '
        'their matrices have no position of a category, and their checklists start with [ ]'),
    'survey_attributes': lazy_gettext('The bank of questions %(bank)s is a survey: it has no '
        'points nor answers to hide, and each student answers it once, so it ignored its points, '
        'attempts, and hide_answers'),
    'survey_fields': lazy_gettext('The question %(question)s was left out: surveys have no '
        'fields, which need right answers'),
    'symbolic_link': lazy_gettext('%(file)s is a symbolic link, so it was ignored: commit the '
        'file instead'),
    'tests_too_big': lazy_gettext('The test cases have more than %(size)s bytes together, so '
        'nobody can run the problem'),
    'too_big': lazy_gettext('%(file)s is larger than %(size)s bytes, so it was ignored'),
    'too_many_concepts': lazy_gettext('The concept map has more than %(count)s concepts, '
        'so it ignored the rest'),
    'too_many_initial_entries': lazy_gettext('The initial folder has more than %(count)s files, '
        'so nobody can run the problem'),
    'too_many_initial_files': lazy_gettext('The initial code of %(language)s has more than '
        '%(count)s files, the most of a solution, so nobody can run the problem'),
    'too_many_items': lazy_gettext('The question %(question)s was left out: a question may '
        'have up to %(count)s items'),
    'too_many_relations': lazy_gettext('The concept map has more than %(count)s '
        'relations, so it ignored the rest'),
    'too_many_requisites': lazy_gettext('The course requires more than %(count)s courses, '
        'directly or through others, so its concept map ignored the ones of the rest'),
    'too_many_solution_tests': lazy_gettext('%(file)s: max_solution_tests is more than the '
        '%(count)s test cases that students may write in the judge, so they may write %(count)s'),
    'too_many_tests': lazy_gettext('The problem has more than %(count)s test cases, so nobody can '
        'run it'),
    'too_many_topics': lazy_gettext('The concept map has more than %(count)s topics, so it '
        'ignored the rest'),
    'unknown_concept': lazy_gettext('The concept %(concept)s is not in the concept map of '
        'the course: add it to the map, or fix its code'),
    'unknown_concept_map_field': lazy_gettext('The concept map: ignored the field %(field)s '
        'of %(place)s, which it does not have: check its spelling and its indentation'),
    'unknown_entry_languages': lazy_gettext('The configuration file of the course: ignored the '
        'languages %(languages)s of %(material)s, which VygOJ does not have'),
    'unknown_field_attribute': lazy_gettext('The question %(question)s: ignored '
        '%(name)s=%(value)s of a field: write the texts that have commas or = between quotes, '
        'e.g. text:["x=1"]'),
    'unknown_fields': lazy_gettext('%(file)s: ignored the fields %(fields)s, which VygOJ does not '
        'have: check their spelling, in lowercase with underscores, e.g. max_duration'),
    'unknown_languages': lazy_gettext('%(file)s: ignored the languages %(languages)s, which VygOJ '
        'does not have'),
    'unknown_page_format': lazy_gettext('%(file)s is not AsciiDoc (.adoc), Markdown (.md), nor '
        'HTML (.html), so the page is empty'),
    'unknown_reassess': lazy_gettext('The concept map: ignored %(concept)s in reassess of '
        '%(place)s: the maps of the courses that this one requires (prerequisites and '
        'corequisites) do not have that concept'),
    'unknown_relation_concept': lazy_gettext('The concept map: ignored %(concept)s in '
        '%(field)s of %(place)s: neither the map nor the ones of the courses that this one '
        'requires have that concept'),
    'unknown_requisite': lazy_gettext('The configuration file of the course: ignored '
        '%(course)s in %(field)s, which must be the key of another course of the configuration '
        'file of the repository, e.g. progra1'),
    'unknown_test': lazy_gettext('%(file)s: ignored %(test)s of tests: no input file of the tests '
        'folder has its numbers'),
    'unknown_test_fields': lazy_gettext('%(file)s: ignored the fields %(fields)s of its test '
        'cases, which VygOJ does not have: check their spelling, in lowercase with underscores, '
        'e.g. min_threads'),
    'unknown_text_locale': lazy_gettext('The concept map: ignored the texts in %(language)s, the '
        'first one in %(place)s: the languages of the texts must be locales of the course '
        '(%(locales)s)'),
    'unlisted_course': lazy_gettext('This problem is recommended for other courses '
        '(%(courses)s), so it may not suit this one: review what it requires of the students. If '
        'it suits them, add %(course)s to the field courses of %(file)s'),
    'unmarked_options': lazy_gettext('The question %(question)s was left out: every option of '
        'its list must start with ( ) or (x), and every item of a checklist with [ ] or [x]'),
    'unnamed_items': lazy_gettext('The question %(question)s was left out: it has several '
        'items, so each one needs a name, e.g. [name=moves] on the line before a list of '
        'options, or number:[8,name=after] in a field'),
}

# Kinds of values that the warnings of WARNING_TEXTS expect
KIND_TEXTS = {
    # MAX_ATTEMPTS of pages/question_reader.py
    'attempts': lazy_gettext('an integer from 1 to 10'),
    'count': lazy_gettext('an integer from 0'),
    # MAX_CREDITS of problems/problem_config.py
    'credits': lazy_gettext('a number from 0 to 100'),
    'default_tests': lazy_gettext('an object with the fields of the test cases of its problems in '
        'default, e.g. {"default": {"points": 10}}'),
    # DATE_PATTERN of problems/problem_config.py
    'day': lazy_gettext('a date that exists, written YYYY-MM-DD, e.g. "2026-12-05"'),
    # MAX_DESCRIPTION_LENGTH of problems/problem_config.py
    'description': lazy_gettext('a text of up to 500 characters'),
    'difficulty': lazy_gettext('"easy", "medium", or "hard"'),
    # DURATION_PATTERN of problems/problem_config.py
    'duration': lazy_gettext('a time such as "1h 30m 0s"'),
    'flag': lazy_gettext('true or false'),
    'initial_code': lazy_gettext('an object with the files of each language, an object of names '
        'and codes, named as the files of its solutions'),
    'integer': lazy_gettext('an integer'),
    'map_concepts': lazy_gettext('an object of concepts by their code, e.g. '
        '{loop: Loop, condition: {name: Condition}}'),
    'map_codes': lazy_gettext('a list of codes of concepts, e.g. [loop, condition]'),
    'map_objectives': lazy_gettext('a list of codes of the objectives of the course, e.g. '
        '[reuse]'),
    'map_reassess': lazy_gettext('a list of codes of concepts of the courses that this one '
        'requires, alone or with their fields, e.g. [loop, {condition: {weight: 0.5}}]'),
    # MAX_SYNONYMS and MAX_NAME_LENGTH of courses/concept_map.py
    'map_synonyms': lazy_gettext('a list of up to 32 texts, or one per language, e.g. {es: '
        '[Bucle], en: [Iteration]}'),
    # MAX_NAME_LENGTH and MAX_DEFINITION_LENGTH of courses/concept_map.py
    'map_text': lazy_gettext('a text, or one per language, e.g. {es: Ciclo, en: Loop}, of up '
        'to 200 characters, or 2000 in a definition'),
    'map_topic': lazy_gettext('an object with the fields name, objectives, reassess, '
        'concepts, and topics'),
    'map_topics': lazy_gettext('an object of topics by their code, e.g. '
        '{loops: {name: Loops, concepts: {...}}}'),
    # MAX_INFO_ITEMS and MAX_INFO_TEXT_LENGTH of problems/problem_config.py
    'names': lazy_gettext('a list of up to 32 texts of up to 120 characters'),
    'none_lines': lazy_gettext('"none" or "lines"'),
    'number': lazy_gettext('a number'),
    'overdue_policy': lazy_gettext('"hidden", "disabled", or "half"'),
    # The range of MAX_POINTS of vyg
    'points': lazy_gettext('a number from -1000000 to 1000000'),
    'positive_count': lazy_gettext('an integer from 1'),
    'positive_points': lazy_gettext('a number more than 0, up to 1000000'),
    # The similarity of a text field of pages/question_reader.py
    'similarity': lazy_gettext('a percentage from 1 to 100, e.g. 80%'),
    # MAX_INFO_ITEMS of problems/problem_config.py
    'requisites': lazy_gettext('a list of up to 32 keys of other courses of the configuration '
        'file of the repository, e.g. [progra1]'),
    'status': lazy_gettext('"draft", or left out when the problem is finished'),
    'tests': lazy_gettext('a list of test cases or an object of settings'),
    'text': lazy_gettext('a text'),
    'texts': lazy_gettext('a list of texts'),
    'threads': lazy_gettext('an integer or "stdin"'),
    # MAX_TIME of problems/problem_config.py
    'time': lazy_gettext('a week from 1 to 1000, alone or with a weekday, e.g. 4 or "4 wed"'),
    'time_unit': lazy_gettext('"week" or "day"'),
    'unit': lazy_gettext('an integer from 1 to 1000'),
    # MAX_WEIGHT of problems/problem_config.py
    'weight': lazy_gettext('a number from 0 to 1000'),
    'words': lazy_gettext('a text or a list of texts'),
}

# Why the file of a concept map could not be included, by the code of its error
# (courses/course_config.py), as INCLUDE_ERRORS of static/js/user/repos.js for the ones of courses
INCLUDE_TEXTS = {
    'invalid_include': lazy_gettext('an include has only the path of a .json or .yaml file of the '
        'repository, relative to its root'),
    'too_many_includes': lazy_gettext('the configuration file includes up to 64 files'),
    'missing_file': lazy_gettext('the repository has no such file'),
    'not_file': lazy_gettext('it is not a file, e.g. it is a symbolic link'),
    'too_big': lazy_gettext('the configuration file and its included files exceed 1 MiB together'),
    'invalid_file': lazy_gettext('it is not valid JSON or YAML'),
    'not_object': lazy_gettext('it is not an object of topics'),
}

# Warnings of the entries of a course and of its sections about the fields that their pages take,
# not only their problems
PAGE_CATALOG_WARNINGS = ('invalid_entry_field', 'invalid_media_url', 'relative_media_url')

def add_catalog_warnings(material: vyg.Material, codes: tuple = tuple(WARNING_TEXTS)):
    """ Add to the problem or page the warnings of the given codes of the entries of its course and
    sections in the catalog, about the fields that they set for the materials inside them
    (parse_courses() of courses/repo_course.py), from the course """
    ancestors = []
    parent = material.get_parent()
    while parent:
        ancestors.append(parent)
        parent = parent.get_parent()
    for ancestor in reversed(ancestors):
        for code, params in ancestor.get_warnings():
            if code in codes:
                material.add_warning(code, params)

def warning_texts(material: vyg.Material) -> list:
    """ Return the texts of the warnings of the material, in the language of the user """
    return [warning_text(code, params) for code, params in material.get_warnings()]

def warning_text(code: str, params: dict) -> str:
    """ Return the text of the warning of the given code and parameters, in the language of the
    user """
    params = dict(params)
    if 'kind' in params:
        params['kind'] = str(KIND_TEXTS.get(params['kind'], params['kind']))
    if 'reason' in params:
        params['reason'] = str(INCLUDE_TEXTS.get(params['reason'], params['reason']))
    return str(WARNING_TEXTS[code]) % params
