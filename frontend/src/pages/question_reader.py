""" Reads the banks of questions of the pages of courses (vyg.QuestionBank) from the output of
asciidoctor with the extension questions_block.rb: the questions in JSON before the HTML of the
page, which has a mark where each bank goes. The professor of the course writes them, so their
mistakes become warnings of the page, which only they see, and the questions with mistakes are
left out of their banks """
import os
import re
from collections.abc import Callable

import vyg
from repos.student_repo import NAME_PATTERN

# The extension of asciidoctor that takes the banks of questions out of the pages
QUESTIONS_EXTENSION = os.path.join(os.path.dirname(os.path.abspath(__file__)),
    'questions_block.rb')

# The random token of a conversion, in the lines around the JSON and in the marks of the banks
TOKEN_PATTERN = re.compile('[0-9a-f]{32}')

# Most attempts of the questions of a bank. A single choice needs no more than its options, since
# each wrong one is disabled, and numbers and texts are not meant to be found by trial and error.
# Each attempt stores a row per variable
MAX_ATTEMPTS = 10

# Mark of the right option of a single choice, (x), and of the others, ( )
RIGHT_MARK = 'x'
WRONG_MARK = ' '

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

class QuestionReader:
    """ Reads the banks of questions of a page from the JSON of questions_block.rb, and adds the
    warnings of their mistakes to the page """

    def __init__(self, page: vyg.Page, clean: Callable[[str], str]):
        """ Read the banks of the given page, with the given function that cleans the HTML of its
        parts, e.g. sanitize it and renumber its headings """
        self.page = page
        self.clean = clean
        # The ids of the questions read, which are unique in the page
        self.ids = set()

    def read_banks(self, json_text: str) -> list:
        """ Return the banks in the JSON (vyg.QuestionBank), in the order of their marks, None
        for the ones without valid questions. Raise ValueError, KeyError, or TypeError if the
        JSON is not the one that questions_block.rb writes """
        data = vyg.from_json(json_text)
        if data['nested']:
            self.page.add_warning('nested_banks', {'count': data['nested']})
        return [self.read_bank(number, bank) for number, bank in enumerate(data['banks'], 1)]

    def read_bank(self, number: int, data: dict) -> vyg.QuestionBank | None:
        """ Return the bank of the given number in the page (from 1) of the given data, or None
        if it has no valid questions """
        attributes = data['attributes']
        bank = vyg.QuestionBank({
            'title': self.clean_text(data['title']),
            'intro': self.clean_text(data['intro']),
            'points': self.points_attribute(number, attributes['points']),
            'attempts': self.count_attribute(number, 'attempts', attributes['attempts'], 1),
            'shuffle': data['shuffle'] is True,
            'hide_answers': data['hide_answers'] is True,
        })
        bank.questions = [question for question in map(self.read_question, data['questions'])
            if question]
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

    def read_question(self, data: dict) -> vyg.Question | None:
        """ Return the question of the given data, or None with a warning if it has mistakes """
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
        names = self.variable_names(name, data['parts'])
        if names is None:
            return None
        question = vyg.Question({'type': 'question', 'name': name}, None)
        for part in data['parts']:
            if 'choice' not in part:
                question.add_html(self.clean(part['html']))
            elif not self.read_choice(question, names.pop(0), part['choice']):
                return None
        if not question.variables:
            self.page.add_warning('no_variables', {'question': name})
            return None
        question.set_feedback(self.clean_text(data['feedback']))
        return question

    def variable_names(self, question: str, parts: list) -> list | None:
        """ Return the names of the variables of the parts of the question of the given name, in
        order, or None with a warning if they are not valid. The only variable of a question may
        have no name: it takes the one of the question. Several need names, unique in it """
        names = [part['name'] for part in parts if 'choice' in part]
        if len(names) == 1 and names[0] is None:
            return [question]
        if None in names:
            self.page.add_warning('unnamed_variables', {'question': question})
            return None
        for index, name in enumerate(names):
            if not NAME_PATTERN.fullmatch(name):
                self.page.add_warning('invalid_variable_name', {'question': question,
                    'name': name})
                return None
            if name in names[:index]:
                self.page.add_warning('repeated_variable', {'question': question, 'name': name})
                return None
        return names

    def read_choice(self, question: vyg.Question, name: str, options: list) -> bool:
        """ Add the single choice of the given name and options to the question, or return False
        with a warning if every option has no mark, or if it has not exactly one right option """
        marks = [option['mark'] for option in options]
        if any(mark not in (RIGHT_MARK, WRONG_MARK) for mark in marks):
            self.page.add_warning('unmarked_options', {'question': question.name})
            return False
        if marks.count(RIGHT_MARK) != 1:
            self.page.add_warning('choice_answers', {'question': question.name})
            return False
        question.add_choice(name,
            [{'html': self.clean_text(option['html']), 'blocks': self.clean_text(option['blocks'])}
                for option in options],
            marks.index(RIGHT_MARK) + 1,
            [self.clean_text(option['feedback']) for option in options])
        return True

    def clean_text(self, html: str) -> str:
        """ Return the HTML cleaned, or an empty text if it has none """
        return self.clean(html) if html else ''
