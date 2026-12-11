""" Reads the banks of questions of the pages of courses (vyg.QuestionBank) from the output of
asciidoctor with the extension questions_block.rb: the questions in JSON before the HTML of the
page, which has a mark where each bank goes, and the HTML of each question a mark where each
field goes. The professor of the course writes them, so their mistakes become warnings of the
page, which only they see, and the questions with mistakes are left out of their banks """
import functools
import os
import re
from collections.abc import Callable

import vyg
from pages.fields import MAX_FIELD_VALUES, NumberField, TextField, asciidoc_text, normal_text
from repos.student_repo import NAME_PATTERN

# The extension of asciidoctor that takes the banks of questions out of the pages
QUESTIONS_EXTENSION = os.path.join(os.path.dirname(os.path.abspath(__file__)),
    'questions_block.rb')

# The random token of a conversion, in the lines around the JSON and in the marks of the banks
TOKEN_PATTERN = re.compile('[0-9a-f]{32}')

# Most attempts of the questions of a bank. A single choice needs no more than its options, since
# each wrong one is disabled, and numbers and texts are not meant to be found by trial and error.
# Each attempt stores a row per item
MAX_ATTEMPTS = 10

# Mark of the right option of a single choice, (x), and of the others, ( )
RIGHT_MARK = 'x'
WRONG_MARK = ' '
# Positions of the categories yes and no of a multiple selection
YES, NO = 1, 2

# Most items of a question (each attempt stores a row per item), and of a matrix, which are
# lettered from a to z, and categories of a matrix, e.g. a scale from 0 to 10
MAX_ITEMS = 50
MAX_MATRIX_ITEMS = 26
MAX_CATEGORIES = 12

# Named attributes of the fields of each kind (questions_block.rb), besides their values: opts=x
# is the attribute x-option
FIELD_ATTRIBUTES = { 'number': ('name',), 'text': ('name', 'similarity', 'case_sensitive-option') }
# The similarity of a text field, a percentage from 1 to 100, e.g. 80%
SIMILARITY_PATTERN = re.compile(r' *([0-9]{1,3}) *%? *')
# A tag of sanitized HTML, where < and > only delimit tags
TAG_PATTERN = re.compile('<[^>]*>')

def split_output(output: str) -> tuple:
    """ Return the token, the JSON of the questions, and the HTML of the page in the output of
    asciidoctor with questions_block.rb: a line with the token, a line with the JSON, a line with
    the token again, and the HTML. Raise ValueError if it does not start with them """
    lines = output.split('\n', 3)
    if len(lines) < 4 or not TOKEN_PATTERN.fullmatch(lines[0]) or lines[2] != lines[0]:
        raise ValueError('the output of asciidoctor has no questions')
    token, json_text, _, content = lines
    return token, json_text, content

def place_banks(content: str, token: str, banks: list) -> tuple:
    """ Return the parts of the HTML of a page around the marks of its banks ({token}-bank-0,
    {token}-bank-1...), and the banks of those marks in their order. The banks that are None (left
    out with a warning) and repeated marks are removed with their marks, so a page without banks
    (or without token) has one part """
    if not token:
        return [content], []
    pieces = re.split(f'{token}-bank-([0-9]+)', content)
    parts, placed = [pieces[0]], []
    for index, html in zip(pieces[1::2], pieces[2::2]):
        bank = banks[int(index)] if int(index) < len(banks) else None
        if bank is None or any(bank is other for other in placed):
            parts[-1] += html
        else:
            placed.append(bank)
            parts.append(html)
    return parts, placed

def names_mistake(names: list) -> tuple | None:
    """ Return the first mistake of the given names of the items of a question, as the code and
    the parameters of its warning, without the question, or None if they have none: too many
    items, items without names, or names that are not valid or are repeated """
    if len(names) > MAX_ITEMS:
        return 'too_many_items', {'count': MAX_ITEMS}
    if None in names:
        return 'unnamed_items', {}
    for index, name in enumerate(names):
        if not NAME_PATTERN.fullmatch(name):
            return 'invalid_item_name', {'name': name}
        if name in names[:index]:
            return 'repeated_item', {'name': name}
    return None

class QuestionReader:
    """ Reads the banks of questions of a page from the JSON of questions_block.rb, and adds the
    warnings of their mistakes to the page """

    def __init__(self, page: vyg.Page, clean: Callable[[str], str], token: str):
        """ Read the banks of the given page, with the given function that cleans the HTML of its
        parts, e.g. sanitize it and renumber its headings, and the token of its conversion, in
        the marks of the fields """
        self.page = page
        self.clean = clean
        self.field_mark = re.compile(f'{re.escape(token)}-field-([0-9]+)')
        # The ids of the questions read, which are unique in the page
        self.ids = set()

    def read_banks(self, json_text: str) -> list:
        """ Return the banks in the JSON (vyg.QuestionBank), in the order of their marks, None
        for the ones without valid questions. Raise ValueError, KeyError, or TypeError if the
        JSON is not the one that questions_block.rb writes """
        data = vyg.from_json(json_text)
        if data['nested']:
            self.page.add_warning('nested_banks', {'count': data['nested']})
        if data['stray_fields']:
            self.page.add_warning('stray_fields', {'count': data['stray_fields']})
        return [self.read_bank(number, bank) for number, bank in enumerate(data['banks'], 1)]

    def read_bank(self, number: int, data: dict) -> vyg.QuestionBank | None:
        """ Return the bank of the given number in the page (from 1) of the given data, or None
        if it has no valid questions. A survey has no points, and one attempt """
        attributes = data['attributes']
        survey = data['survey'] is True
        if data['anonymous'] is True and not survey:
            self.page.add_warning('anonymous_without_survey', {'bank': number})
        if survey and (attributes['points'] is not None or attributes['attempts'] is not None
                or data['hide_answers'] is True):
            self.page.add_warning('survey_attributes', {'bank': number})
        bank = vyg.QuestionBank({
            'title': self.clean_text(data['title']),
            'intro': self.clean_text(data['intro']),
            'points': 0 if survey else self.points_attribute(number, attributes['points']),
            'attempts': 1 if survey else self.count_attribute(number, 'attempts',
                attributes['attempts'], 1),
            'shuffle': data['shuffle'] is True,
            'hide_answers': data['hide_answers'] is True and not survey,
            'survey': survey,
            'anonymous': data['anonymous'] is True and survey,
        })
        read = functools.partial(self.read_question, survey=survey)
        bank.questions = [question for question in map(read, data['questions']) if question]
        if not bank.questions:
            self.page.add_warning('empty_bank', {'bank': number})
            return None
        count = len(bank.questions)
        bank.choose = self.count_attribute(number, 'choose', attributes['choose'], count)
        if bank.choose > count:
            self.page.add_warning('choose_too_large', {'bank': number, 'choose': bank.choose,
                'count': count})
            bank.choose = count
        return bank

    def points_attribute(self, number: int, value: str | None) -> int | float:
        """ Return the points of each question of the bank of the given number, the given value
        of its points attribute, or 1 if it is not a number more than 0, up to MAX_POINTS """
        try:
            points = float(value) if value is not None else 1
        except ValueError:
            points = 0
        # NaN is not in the range either
        if not 0 < points <= vyg.MAX_POINTS:
            self.page.add_warning('invalid_bank_attribute', {'bank': number, 'name': 'points',
                'value': value, 'kind': 'positive_points'})
            return 1
        return int(points) if points.is_integer() else points

    def count_attribute(self, number: int, name: str, value: str | None, default: int) -> int:
        """ Return the given value of an attribute of the bank of the given number that counts
        something, choose or attempts, an integer from 1 (attempts up to MAX_ATTEMPTS), or else
        the default """
        if value is None:
            return default
        count = int(value) if re.fullmatch('[0-9]{1,9}', value.strip()) else 0
        most = MAX_ATTEMPTS if name == 'attempts' else count
        if not 1 <= count <= most:
            self.page.add_warning('invalid_bank_attribute', {'bank': number, 'name': name,
                'value': value, 'kind': 'attempts' if name == 'attempts' else 'positive_count'})
            return default
        return count

    def read_question(self, data: dict, survey: bool) -> vyg.Question | None:
        """ Return the question of the given data, of a survey or not, or None with a warning if it
        has mistakes """
        name = data['id']
        if not NAME_PATTERN.fullmatch(name):
            self.page.add_warning('invalid_question_id', {'question': name})
            return None
        if name in self.ids:
            self.page.add_warning('repeated_question', {'question': name})
            return None
        self.ids.add(name)
        if data['points'] is not None:
            self.page.add_warning('question_points', {'question': name})
        names = self.item_names(name, data['parts'])
        if names is None:
            return None
        question = vyg.Question({'type': 'question', 'name': name}, None)
        if not self.read_parts(question, data['parts'], names, survey):
            return None
        if not question.items:
            self.page.add_warning('no_items', {'question': name})
            return None
        question.set_feedback(self.clean_text(data['feedback']))
        return question

    def item_names(self, question: str, parts: list) -> list | None:
        """ Return the names of the items of the parts of the question of the given name, its
        single choices, fields, and items of matrices, in order, or None with a warning if they
        are not valid or too many. The only item of a question may have no name: it takes the one
        of the question. Several need names, unique in it, and an item of a matrix without name
        takes its position in the matrix (1, 2, 3...); one with several names is a mistake """
        names = []
        for part in parts:
            if 'choice' in part:
                names.append(part['name'])
            elif 'matrix' in part or 'checks' in part:
                items = part['matrix']['items'] if 'matrix' in part else part['checks']
                if any(len(item['names']) > 1 for item in items):
                    self.page.add_warning('several_item_names', {'question': question})
                    return None
                names += [(item['names'] or [str(position)])[0]
                    for position, item in enumerate(items, 1)]
            else:
                names += [field['attributes'].get('name') for field in part['fields']]
        if len(names) == 1 and names[0] is None:
            return [question]
        mistake = names_mistake(names)
        if mistake:
            code, params = mistake
            self.page.add_warning(code, {'question': question, **params})
            return None
        return names

    def read_choice(self, question: vyg.Question, name: str, options: list, survey: bool) -> bool:
        """ Add the single choice of the given name and options to the question, of a survey or
        not, or return False with a warning if an option has no mark, or if it has not exactly one
        right option, or any in a survey """
        marks = [option['mark'] for option in options]
        if any(mark not in (RIGHT_MARK, WRONG_MARK) for mark in marks):
            self.page.add_warning('unmarked_options', {'question': question.name})
            return False
        if survey and RIGHT_MARK in marks:
            self.page.add_warning('survey_answers', {'question': question.name})
            return False
        if not survey and marks.count(RIGHT_MARK) != 1:
            self.page.add_warning('choice_answers', {'question': question.name})
            return False
        question.add_choice(name, list(map(self.item_text, options)),
            None if survey else marks.index(RIGHT_MARK) + 1,
            [self.clean_text(option['feedback']) for option in options])
        return True

    def read_matrix(self, question: vyg.Question, part: dict, names: list, survey: bool) -> bool:
        """ Add the matrix or multiple selection of the given part to the question, of a survey or
        not, with the first names of the given ones, which it takes, or return False with a
        warning if it has mistakes (matrix_answers()), or too many items or categories """
        answers = self.matrix_answers(question.name, part, survey)
        if answers is None:
            return False
        categories, rights = answers
        items = part['checks'] if 'checks' in part else part['matrix']['items']
        if len(items) > MAX_MATRIX_ITEMS or len(categories or ()) > MAX_CATEGORIES:
            self.page.add_warning('large_matrix', {'question': question.name,
                'items': MAX_MATRIX_ITEMS, 'categories': MAX_CATEGORIES})
            return False
        question.add_matrix([names.pop(0) for _ in items], list(map(self.item_text, items)),
            categories, [None] * len(items) if survey else rights,
            [self.clean_text(item['feedback']) for item in items])
        return True

    def matrix_answers(self, question: str, part: dict, survey: bool) -> tuple | None:
        """ Return the categories of the matrix or multiple selection of the given part of the
        question of the given name, of a survey or not (None for yes and no), and the positions of
        the right categories of its items, or None with a warning if it has mistakes: lists inside
        its items (other marks), items of checklists without boxes, categories without the mark
        ( ), or with (x), items without their right category, or with one in a survey """
        items = part['checks'] if 'checks' in part else part['matrix']['items']
        if any(item['nested_list'] for item in items):
            self.page.add_warning('nested_items', {'question': question})
            return None
        if 'checks' in part:
            if not all(item['checkbox'] is True for item in items):
                self.page.add_warning('unmarked_options', {'question': question})
                return None
            categories = None
            rights = [YES if item['checked'] is True else NO for item in items]
        else:
            options = part['matrix']['categories']
            if not options or any(option['mark'] != WRONG_MARK for option in options):
                self.page.add_warning('matrix_categories', {'question': question})
                return None
            categories = [self.clean_text(option['html']) for option in options]
            rights = [int(item['key']) if item['key'] else None for item in items]
            if not survey and not all(right and right <= len(categories) for right in rights):
                self.page.add_warning('matrix_answers', {'question': question})
                return None
        if survey and any(item.get('checked') or item.get('key') for item in items):
            self.page.add_warning('survey_answers', {'question': question})
            return None
        return categories, rights

    def item_text(self, data: dict) -> dict:
        """ Return the text of an option or of an item of a matrix of the given data, cleaned: its
        HTML and the blocks attached to it """
        return {'html': self.clean_text(data['html']), 'blocks': self.clean_text(data['blocks'])}

    def read_parts(self, question: vyg.Question, parts: list, names: list, survey: bool) -> bool:
        """ Add the given parts of the text of the question, of a survey or not, its HTML, single
        choices, matrices, and fields, with the given names of its items, or return False with a
        warning if one has mistakes, or a survey has fields, which have right answers """
        for part in parts:
            if 'choice' in part:
                read = self.read_choice(question, names.pop(0), part['choice'], survey)
            elif 'matrix' in part or 'checks' in part:
                read = self.read_matrix(question, part, names, survey)
            elif survey and part['fields']:
                self.page.add_warning('survey_fields', {'question': question.name})
                read = False
            else:
                read = self.read_text(question, part, names)
            if not read:
                return False
        return True

    def read_text(self, question: vyg.Question, part: dict, names: list) -> bool:
        """ Add the HTML of the given part of the text of the question, cleaned, and its fields
        where their marks are, with the first names of the given ones, which it takes, or return
        False with a warning if a field has mistakes, or its mark is not in the text of the HTML
        once, e.g. inside an attribute """
        html = self.clean(part['html'])
        fields = part['fields']
        keys = [self.read_field(question.name, field) for field in fields]
        if None in keys:
            return False
        pieces = self.field_mark.split(html)
        marks = [int(number) for number in pieces[1::2]]
        in_text = [int(number) for number in self.field_mark.findall(TAG_PATTERN.sub('', html))]
        if marks != list(range(len(fields))) or in_text != marks:
            self.page.add_warning('misplaced_field', {'question': question.name})
            return False
        question.add_html(pieces[0])
        for field, key, text in zip(fields, keys, pieces[2::2]):
            question.add_field(names.pop(0), field['kind'], key)
            question.add_html(text)
        return True

    def read_field(self, question: str, field: dict) -> NumberField | TextField | None:
        """ Return the answer key of the given field of the question of the given name, or None
        with a warning if its values are not valid. Its unknown attributes are ignored with a
        warning, e.g. text:[x=1], whose text needs quotes """
        attributes = field['attributes']
        kind = field['kind']
        for name, value in attributes.items():
            if name not in FIELD_ATTRIBUTES.get(kind, ()):
                self.page.add_warning('unknown_field_attribute', {'question': question,
                    'name': name.removesuffix('-option'), 'value': value})
        values = field['values']
        if kind == 'number':
            try:
                return NumberField(values)
            except ValueError:
                self.page.add_warning('invalid_number_field', {'question': question,
                    'values': ','.join(values)})
                return None
        texts = [asciidoc_text(value) for value in values]
        if None in texts:
            self.page.add_warning('formatted_field_text', {'question': question,
                'text': values[texts.index(None)]})
            return None
        texts = [normal_text(text) for text in texts]
        if not 0 < len(texts) <= MAX_FIELD_VALUES or None in texts:
            self.page.add_warning('invalid_text_field', {'question': question})
            return None
        return TextField(texts, self.similarity(question, attributes.get('similarity')),
            'case_sensitive-option' in attributes)

    def similarity(self, question: str, value: str | None) -> float:
        """ Return the similarity of a text field of the question of the given name, the given
        value of its similarity attribute as a fraction, e.g. 0.8 for 80%, or 1 if it has none
        or it is not a percentage from 1 to 100 """
        if value is None:
            return 1.0
        match = SIMILARITY_PATTERN.fullmatch(value)
        if not match or not 1 <= int(match[1]) <= 100:
            self.page.add_warning('invalid_field_attribute', {'question': question,
                'name': 'similarity', 'value': value, 'kind': 'similarity'})
            return 1.0
        return int(match[1]) / 100

    def clean_text(self, html: str) -> str:
        """ Return the HTML cleaned, or an empty text if it has none """
        return self.clean(html) if html else ''
