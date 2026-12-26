""" The questions of a page for a student: the ones drawn from each bank, the options of their
single choices and the items of their matrices in the order shown to the student, the grading of
their answers, and the views of the questions that templates/question.html shows, without their
answer keys until they close, except in a review of their professor """
import hashlib
import random
import re
import string

import vyg
from courses.material_points import normal_points
from pages.answer import QuestionState
from pages.fields import normal_text, student_number

# Position of an option of a single choice as the page shows it, from 1
POSITION_PATTERN = re.compile('[1-9][0-9]{0,3}')

def seeded_random(*parts: str) -> random.Random:
    """ Return a generator of random numbers seeded with the given texts, so the same texts give
    the same numbers in every worker and every visit, without storing them """
    text = '\0'.join(parts).encode('utf-8', errors='surrogatepass')
    return random.Random(int.from_bytes(hashlib.sha256(text).digest(), 'big'))

class PageQuestions:
    """ The questions of a page for a student in a section: the ones drawn for them from each bank,
    and their state with the answers of the student """

    def __init__(self, page: vyg.Page, username: str, answers: dict, review: bool = False,
            overdue: bool = False):
        """ Draw the questions of the page for the user of the given username, with their answers
        in the section of the page, as Answer.load() returns them. In a review, their professor
        sees them read only, with their answer keys (key_of()), which the page hides behind a
        button. After the deadline of the page, or in an archived section (overdue), the student
        sees them read only too, and the ones that they did not close keep their answers hidden:
        other sections may still be answering them. So does its professor in the version of a
        section whose questions changed later (page_questions() of page_controller.py) """
        self.page = page
        self.username = username
        self.review = review
        self.overdue = overdue
        # Neither a review nor a page after its deadline takes answers
        self.read_only = review or overdue
        # The questions drawn from each bank, in the order of the bank
        self.drawn = [self.draw(index, bank, answers) for index, bank in enumerate(page.banks)]
        # The state of each question drawn, by name
        self.states = { question.name: QuestionState(bank, question, answers.get(question.name, {}))
            for bank, questions in zip(page.banks, self.drawn) for question in questions }

    def draw(self, index: int, bank: vyg.QuestionBank, answers: dict) -> list:
        """ Return the questions of the bank of the given index drawn for the user, in the order of
        the bank: the ones that they answered first, and then others in a random order seeded by
        the user, the course, the page, and the index of the bank, so they get the same ones in
        each visit. A question that they answered stays drawn when the bank changes """
        order = list(range(len(bank.questions)))
        seeded_random(self.username, self.page.get_course().name, self.page.name,
            str(index)).shuffle(order)
        # A stable sort keeps the random order among the answered ones and among the others
        order.sort(key=lambda position: bank.questions[position].name not in answers)
        return [bank.questions[position] for position in sorted(order[:bank.choose])]

    def is_drawn(self, question: vyg.Question) -> bool:
        """ True if the question was drawn for the user """
        return question.name in self.states

    def state(self, question: vyg.Question) -> QuestionState:
        """ Return the state of a question drawn for the user """
        return self.states[question.name]

    def update(self, question: vyg.Question, attempts: dict):
        """ Replace the state of a question drawn for the user with the one of the given answers,
        as {attempt: {item: (value, score)}}, e.g. after a new attempt. The question stays
        drawn, and so do the others """
        self.states[question.name] = QuestionState(self.state(question).bank, question, attempts)

    def option_order(self, question: vyg.Question, name: str) -> list:
        """ Return the positions in the page (from 1) of the options of the single choice of the
        given name of the question, in the order that the user sees them: shuffled for them if
        its bank says so, seeded by the user, the course, the page, the question, and the item """
        positions = list(range(1, len(question.items[name]['options']) + 1))
        self.shuffle(question, name, positions)
        return positions

    def item_order(self, question: vyg.Question, names: list) -> list:
        """ Return the given names of the items of a matrix of the question in the order that the
        user sees them: shuffled for them if its bank says so, as option_order(), seeded with the
        name of its first item. Its categories are never shuffled, e.g. the ones of a scale """
        names = list(names)
        self.shuffle(question, names[0], names)
        return names

    def shuffle(self, question: vyg.Question, name: str, values: list):
        """ Shuffle the given values in place if the bank of the question shuffles, seeded by the
        user, the course, the page, the question, and the given name """
        if self.state(question).bank.shuffle:
            seeded_random(self.username, self.page.get_course().name, self.page.name,
                question.name, name).shuffle(values)

    def parse_value(self, question: vyg.Question, name: str, text: str) -> str | None:
        """ Return the value of the item of the given name of the question for the given text of
        a form, or None if it is not valid: the position in the page of the option of a single
        choice that the user sees at the position of the text, the position of a category of an
        item of a matrix, or the number or the text of a field in normal form (pages/fields.py) """
        if not isinstance(text, str):
            return None
        item = question.items[name]
        if item['kind'] == 'number':
            return student_number(text)
        if item['kind'] == 'text':
            return normal_text(text)
        if not POSITION_PATTERN.fullmatch(text):
            return None
        shown = int(text)
        if item['kind'] == 'matrix':
            return text if shown <= category_count(item) else None
        positions = self.option_order(question, name)
        return str(positions[shown - 1]) if shown <= len(positions) else None

    @staticmethod
    def score(question: vyg.Question, name: str, value: str) -> float:
        """ Return the score of the value of the item of the given name of the question, from 0
        to 1: 1 for the right option of a single choice or the right category of an item of a
        matrix, 0 for the others, the one of the answer key of a field, e.g. the similarity of a
        text, and 0 in a survey, which has no right answers """
        key = question.right_value(name)
        if key is None:
            return 0.0
        if question.items[name]['kind'] in ('choice', 'matrix'):
            return 1.0 if value == str(key) else 0.0
        return key.score(value)

    def grade(self) -> float:
        """ Return the grade of the user in the page: the percentage of its points that their
        questions earned, or 0 if it has no points """
        total = self.page.calculate_total_points()
        if not total:
            return 0
        return 100 * sum(state.grade() for state in self.states.values()) / total

    def earned_points(self) -> int | float:
        """ Return the points that the questions of the user earned (normal_points()) """
        return normal_points(sum(state.grade() for state in self.states.values()))

    def bank_views(self) -> list:
        """ Return the views of the banks of the page for the template: their bank and the views
        of the questions drawn for the user """
        return [{'bank': bank, 'questions': [self.question_view(question) for question in drawn]}
            for bank, drawn in zip(self.page.banks, self.drawn)]

    def question_view(self, question: vyg.Question) -> dict:
        """ Return the view of a question drawn for the user, which templates/question.html
        shows: its parts, its options in the order of the user with their state, its attempts and
        points, and its explanation when it closes. It has no answer keys while it is open. A
        question of a survey is answered when it closes, and has no points nor marks """
        state = self.state(question)
        closed = state.closed()
        parts = []
        for part in question.parts:
            if 'item' in part:
                parts.append(self.item_view(question, part['item']))
            elif 'matrix' in part:
                parts.append(self.matrix_view(question, part))
            else:
                parts.append(part)
        return {
            'name': question.name,
            'parts': parts,
            'status': ('answered' if state.bank.survey and closed else 'solved' if state.solved()
                else 'closed' if closed else 'open'),
            'survey': state.bank.survey,
            # None after the deadline, when the attempts left are lost, or where the questions
            # take no answers
            'attempts_left': None if self.overdue else state.bank.attempts - state.used(),
            'earned': normal_points(state.grade()),
            'points': state.bank.points,
            'feedback': question.get_feedback() if closed else '',
            'readonly': self.read_only,
        }

    def item_view(self, question: vyg.Question, name: str) -> dict:
        """ Return the view of the item of the given name of the question, a single choice
        (choice_view()) or a field (field_view()) """
        if question.items[name]['kind'] == 'choice':
            return self.choice_view(question, name)
        return self.field_view(question, name)

    def field_view(self, question: vyg.Question, name: str) -> dict:
        """ Return the view of the field of the given name of the question: its kind, the last
        value of the user, its state, right, similar (a text that is right, but not equal to a
        right one, with its similarity in percent), or wrong, and whether it is locked: it is
        right or the question is closed. The right answer is revealed when the question closes
        without it, unless its bank hides answers """
        state = self.state(question)
        closed = state.closed()
        last = state.last_value(name)
        score = state.right_scores.get(name)
        status = ('' if last is None else 'wrong' if score is None
            else 'right' if score >= 1 else 'similar')
        reveal = closed and score is None and not state.bank.hide_answers
        key = self.key_of(question, name)
        return {
            'item': name,
            'kind': question.items[name]['kind'],
            'value': last or '',
            'status': status,
            # Rounded down, so a text 99.6% similar is not shown as 100%
            'similarity': int(score * 100) if status == 'similar' else None,
            'locked': score is not None or closed or self.read_only,
            'answer': question.right_value(name).answer() if reveal else '',
            'key': key.key() if key is not None else '',
        }

    def choice_view(self, question: vyg.Question, name: str) -> dict:
        """ Return the view of the single choice of the given name of the question: its options in
        the order of the user, each one with its value (its position in that order), its text, its
        mark (option_status()), and the explanation of the options that the user chose. Wrong
        options are disabled, and every option when the item is right or the question is
        closed """
        state = self.state(question)
        locked = name in state.right or state.closed() or self.read_only
        last = state.last_value(name)
        key = self.key_of(question, name)
        options = []
        for shown, position in enumerate(self.option_order(question, name), 1):
            value = str(position)
            option = question.items[name]['options'][position - 1]
            status = self.option_status(question, name, value)
            chosen = status in ('right', 'wrong') or (state.bank.survey and value == last)
            options.append({
                'value': shown,
                'html': option['html'],
                'blocks': option['blocks'],
                'status': status,
                'checked': locked and value == last,
                'disabled': locked or status == 'wrong',
                'feedback': question.option_feedback(name, position) if chosen else '',
                'key': value == str(key),
            })
        return {'item': name, 'kind': 'choice', 'options': options, 'locked': locked}

    def option_status(self, question: vyg.Question, name: str, value: str) -> str:
        """ Return the mark of the option of the given value (its position in the page) of the
        single choice of the given name of the question: right if the user chose it last and it
        is right, wrong if they chose it and it failed, answer if it is the right option revealed
        when the question closes without it, unless its bank hides answers, or else an empty
        text, also in a survey """
        state = self.state(question)
        if state.bank.survey:
            return ''
        if value == state.right.get(name):
            return 'right'
        if value in state.wrong[name]:
            return 'wrong'
        reveal = state.closed() and name not in state.right and not state.bank.hide_answers
        return 'answer' if reveal and value == str(question.right_value(name)) else ''

    def matrix_view(self, question: vyg.Question, part: dict) -> dict:
        """ Return the view of a matrix of the question: its categories (None for yes and no), and
        its items in the order of the user, lettered from a (matrix_item_view()). While the
        question is open, the page only tells how many items are right after an attempt, since
        marking a wrong one would point to its answer """
        state = self.state(question)
        closed = state.closed()
        names = self.item_order(question, part['matrix'])
        return {
            'kind': 'matrix',
            'categories': part['categories'],
            'items': [self.matrix_item_view(question, name, letter)
                for letter, name in zip(string.ascii_lowercase, names)],
            'locked': closed or self.read_only,
            # After a failed attempt of an open question, how many items are right
            'right_count': (sum(name in state.right for name in names)
                if state.used() and not closed and not state.bank.survey else None),
        }

    def matrix_item_view(self, question: vyg.Question, name: str, letter: str) -> dict:
        """ Return the view of the item of a matrix of the given name and letter of the question:
        its text, and its categories, with the last one that the user chose checked. While the
        question is open, it has no marks. When it closes, the category chosen is marked right or
        wrong, with the explanation of the item, and the right category of a wrong item is
        revealed, unless its bank hides answers. In a survey, it has no marks """
        state = self.state(question)
        closed = state.closed()
        last = state.last_value(name)
        right = name in state.right
        marked = closed and not state.bank.survey and last is not None
        reveal = closed and not state.bank.survey and not state.bank.hide_answers and not right
        answer = str(question.right_value(name)) if reveal else None
        key = str(self.key_of(question, name))
        return {
            'item': name,
            'letter': letter,
            'html': question.items[name]['html'],
            'blocks': question.items[name]['blocks'],
            'status': ('right' if right else 'wrong') if marked else '',
            'cells': [{
                'value': str(position),
                'checked': str(position) == last,
                'status': (('right' if right else 'wrong') if marked and str(position) == last
                    else 'answer' if str(position) == answer else ''),
                'key': str(position) == key,
            } for position in range(1, category_count(question.items[name]) + 1)],
            'feedback': question.item_feedback(name) if closed else '',
        }

    def key_of(self, question: vyg.Question, name: str):
        """ Return the answer key of the item of the given name of the question for the professor
        who reviews a student: the position of its right option or category, or the answer key of
        its field (fields.py), whose key() tells every right value. Return None out of a review,
        and in a survey, which has none """
        return question.right_value(name) if self.review else None

def category_count(item: dict) -> int:
    """ Return the number of categories of an item of a matrix: 2, yes and no, in a multiple
    selection """
    return len(item['categories']) if item['categories'] is not None else 2
