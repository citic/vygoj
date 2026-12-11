""" The questions of a page for a student: the ones drawn from each bank, the options of their
single choices in the order shown to the student, the grading of their answers, and the views of
the questions that templates/question.html shows, without their answer keys until they close """
import hashlib
import random
import re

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

    def __init__(self, page: vyg.Page, username: str, answers: dict):
        """ Draw the questions of the page for the user of the given username, with their answers
        in the section of the page, as Answer.load() returns them """
        self.page = page
        self.username = username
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
        as {attempt: {variable: (value, score)}}, e.g. after a new attempt. The question stays
        drawn, and so do the others """
        self.states[question.name] = QuestionState(self.state(question).bank, question, attempts)

    def option_order(self, question: vyg.Question, name: str) -> list:
        """ Return the positions in the page (from 1) of the options of the single choice of the
        given name of the question, in the order that the user sees them: shuffled for them if
        its bank says so, seeded by the user, the course, the page, the question, and the
        variable """
        state = self.state(question)
        positions = list(range(1, len(question.variables[name]['options']) + 1))
        if state.bank.shuffle:
            seeded_random(self.username, self.page.get_course().name, self.page.name,
                question.name, name).shuffle(positions)
        return positions

    def parse_value(self, question: vyg.Question, name: str, text: str) -> str | None:
        """ Return the value of the variable of the given name of the question for the given text
        of a form, or None if it is not valid: the position in the page of the option of a
        single choice that the user sees at the position of the text, or the number or the text
        of a field in normal form (pages/fields.py) """
        if not isinstance(text, str):
            return None
        kind = question.variables[name]['kind']
        if kind == 'number':
            return student_number(text)
        if kind == 'text':
            return normal_text(text)
        if not POSITION_PATTERN.fullmatch(text):
            return None
        positions = self.option_order(question, name)
        shown = int(text)
        return str(positions[shown - 1]) if shown <= len(positions) else None

    @staticmethod
    def score(question: vyg.Question, name: str, value: str) -> float:
        """ Return the score of the value of the variable of the given name of the question, from
        0 to 1: 1 for the right option of a single choice, 0 for the others, and the one of the
        answer key of a field, e.g. the similarity of a text """
        key = question.right_value(name)
        if question.variables[name]['kind'] == 'choice':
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
        points, and its explanation when it closes. It has no answer keys while it is open """
        state = self.state(question)
        closed = state.closed()
        return {
            'name': question.name,
            'parts': [part if 'html' in part else self.variable_view(question, part['variable'])
                for part in question.parts],
            'status': 'solved' if state.solved() else 'closed' if closed else 'open',
            'attempts_left': state.bank.attempts - state.used(),
            'earned': normal_points(state.grade()),
            'points': state.bank.points,
            'feedback': question.get_feedback() if closed else '',
        }

    def variable_view(self, question: vyg.Question, name: str) -> dict:
        """ Return the view of the variable of the given name of the question, a single choice
        (choice_view()) or a field (field_view()) """
        if question.variables[name]['kind'] == 'choice':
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
        return {
            'variable': name,
            'kind': question.variables[name]['kind'],
            'value': last or '',
            'status': status,
            # Rounded down, so a text 99.6% similar is not shown as 100%
            'similarity': int(score * 100) if status == 'similar' else None,
            'locked': score is not None or closed,
            'answer': question.right_value(name).answer() if reveal else '',
        }

    def choice_view(self, question: vyg.Question, name: str) -> dict:
        """ Return the view of the single choice of the given name of the question: its options in
        the order of the user, each one with its value (its position in that order), its text, its
        state, and the explanation of the options that the user chose. Wrong options are
        disabled, and every option when the variable is right or the question is closed. The
        right option is revealed when the question closes without it, unless its bank hides
        answers """
        state = self.state(question)
        closed = state.closed()
        locked = name in state.right or closed
        reveal = closed and name not in state.right and not state.bank.hide_answers
        right = str(question.right_value(name))
        last = state.last_value(name)
        options = []
        for shown, position in enumerate(self.option_order(question, name), 1):
            value = str(position)
            option = question.variables[name]['options'][position - 1]
            chosen = value in state.wrong[name] or value == state.right.get(name)
            options.append({
                'value': shown,
                'html': option['html'],
                'blocks': option['blocks'],
                'status': ('right' if value == state.right.get(name)
                    else 'wrong' if value in state.wrong[name]
                    else 'answer' if reveal and value == right else ''),
                'checked': locked and value == last,
                'disabled': locked or value in state.wrong[name],
                'feedback': question.option_feedback(name, position) if chosen else '',
            })
        return {'variable': name, 'kind': 'choice', 'options': options, 'locked': locked}
