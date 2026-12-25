""" The answers of students to the questions of the pages of courses, a row per item and attempt,
and the state of each question for a student that they give: attempts, scores, grade, and whether
it is closed """
import vyg
from db import db

# Longest value of an item, in characters, e.g. the position of an option of a single choice, or
# the text of a field, of up to MAX_TEXT_LENGTH characters (pages/fields.py)
MAX_VALUE_LENGTH = 256

class Answer(db.Model):
    """ The value that a student gave to an item of a question of a page in an attempt, and its
    score. The rows of a question are its attempts, numbered from 1 """
    __tablename__ = 'answers'
    # An attempt answers each item once, so two requests of the same attempt (e.g. from two tabs)
    # cannot both store it. Its index finds the answers of a user in a page too
    __table_args__ = (db.UniqueConstraint('user_id', 'course', 'section_code', 'page', 'question',
        'item', 'attempt', name='answers_attempt_key'),)
    id = db.Column(db.Integer, primary_key=True)
    # The student. Deleting the user deletes their answers
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    # Names of the course and the page, as in vygoj.json, e.g. 'CI0112' and 'file_concept', and
    # the code of the section of the student (NO_SECTION_CODE outside a section), so a student
    # who repeats the course in another section starts again, as the branches of the student repo
    course = db.Column(db.String(64), nullable=False)
    section_code = db.Column(db.String(10), nullable=False)
    page = db.Column(db.String(64), nullable=False)
    # Id of the question in the page, e.g. 'cursor_count', and name of the item in it, the id of
    # the question if it has only one, e.g. (array, complexity, read) for the item read of the
    # question complexity of the page array
    question = db.Column(db.String(64), nullable=False)
    item = db.Column(db.String(64), nullable=False)
    # Number of the attempt, from 1
    attempt = db.Column(db.Integer, nullable=False)
    # The value given, as text: the position of the option in the page (from 1) of a single
    # choice or of the category of an item of a matrix, or the number or text of a field, in
    # normal form (pages/fields.py)
    value = db.Column(db.String(MAX_VALUE_LENGTH), nullable=False)
    # Score of the value, from 0 (wrong) to 1 (right), e.g. 0.9 for a text 90% similar to a right
    # one, which is right too. The answers of surveys score 0: they have no right answers
    score = db.Column(db.Float, nullable=False)
    # When it was answered
    time = db.Column(db.DateTime(timezone=True), nullable=False)

    @staticmethod
    def load(user_id: int, course: str, section_code: str, page: str) -> dict:
        """ Return the answers of the user to the questions of the page of the course in the
        section of the given code, as {question: {attempt: {item: (value, score)}}} """
        rows = db.session.execute(db.select(Answer.question, Answer.attempt, Answer.item,
            Answer.value, Answer.score).filter_by(user_id=user_id, course=course,
            section_code=section_code, page=page))
        answers = {}
        for question, attempt, item, value, score in rows:
            answers.setdefault(question, {}).setdefault(attempt, {})[item] = (value, score)
        return answers

    @staticmethod
    def answered_items(course: str, page: str, section_codes: list) -> dict:
        """ Return the items of the questions of the page of the course that students of each
        section of the given codes answered, as {section_code: {question: {item}}}, only for the
        sections with answers """
        rows = db.session.execute(db.select(Answer.section_code, Answer.question, Answer.item)
            .distinct().where(Answer.course == course, Answer.page == page,
                Answer.section_code.in_(section_codes)))
        answered = {}
        for code, question, item in rows:
            answered.setdefault(code, {}).setdefault(question, set()).add(item)
        return answered

    @staticmethod
    def answered_pages(course: str, section_code: str) -> list:
        """ Return the names of the pages of the course whose questions students of the section of
        the given code answered, in alphabetical order """
        return list(db.session.scalars(db.select(Answer.page).distinct()
            .where(Answer.course == course, Answer.section_code == section_code)
            .order_by(Answer.page)))

class QuestionState:
    """ The state of a question of a bank for a student, from their answers: the attempts used,
    the score of each attempt, the items right in the last attempt, with a score more than 0, and
    the values that failed, with a score of 0, e.g. the wrong options of a single choice, which
    are disabled. A single choice or a field answered right is locked, so the next attempts store
    its value again; the items of a matrix are answered again in each attempt, since the page does
    not tell which ones are right. A text similar enough to a right one is right, with its
    similarity as its score. Only the items of the question count: the answers of a renamed item
    stay in the database, but they are not shown nor counted """

    def __init__(self, bank: vyg.QuestionBank, question: vyg.Question, attempts: dict):
        """ Make the state of the question of the bank with its answers, as {attempt: {item:
        (value, score)}} (Answer.load()) """
        self.bank = bank
        self.question = question
        # The answers of each attempt by its number, and in order
        self.answers = attempts
        self.attempts = [attempts[number] for number in sorted(attempts)]
        # The values of each item that failed, by name
        self.wrong = { name: set() for name in question.items }
        for answers in self.attempts:
            for name, (value, score) in answers.items():
                if name in self.wrong and score <= 0:
                    self.wrong[name].add(value)
        # The right value of each item answered right in the last attempt, and its score, by name
        last = self.attempts[-1] if self.attempts else {}
        self.right = { name: value for name, (value, score) in last.items()
            if name in question.items and score > 0 }
        self.right_scores = { name: last[name][1] for name in self.right }

    def next_values(self, values: dict) -> tuple:
        """ Return the values of the items of the question in its next attempt, from the ones that
        the student gave ({name: value}, None for the items without a valid one), and None, or
        else None and the kind of an item without a valid value """
        checked = {}
        for name, item in self.question.items.items():
            # A single choice or a field answered right is locked, so it keeps its right value, but
            # the items of a matrix are answered again: the page does not tell which ones are right
            locked = self.right.get(name) if item['kind'] != 'matrix' else None
            value = locked or values.get(name)
            # The options that failed are disabled in the page, but a field may keep its value
            if value is None or (item['kind'] == 'choice' and value in self.wrong[name]):
                return None, item['kind']
            checked[name] = value
        return checked, None

    def used(self) -> int:
        """ Return the number of attempts used """
        return len(self.attempts)

    def next_attempt(self) -> int:
        """ Return the number of the next attempt """
        return self.used() + 1

    def solved(self) -> bool:
        """ True if every item was answered right in the last attempt """
        return len(self.right) == len(self.question.items)

    def closed(self) -> bool:
        """ True if the question takes no more attempts: it is solved, or its attempts ran out,
        e.g. a question of a survey after its answer """
        return self.solved() or self.used() >= self.bank.attempts

    def attempt_score(self, number: int) -> float:
        """ Return the score of the attempt of the given number (from 1), the average of the
        scores of the items of the question, 0 for the ones not answered """
        answers = self.attempts[number - 1]
        return sum(answers[name][1] if name in answers else 0
            for name in self.question.items) / len(self.question.items)

    def grade(self) -> float:
        """ Return the points that the question earned: its best attempt, where the attempt i
        with score s earns s × P / i, P the points of the question """
        return max((self.attempt_score(number) * self.bank.points / number
            for number in range(1, self.used() + 1)), default=0)

    def last_value(self, name: str) -> str | None:
        """ Return the last value given to the item of the given name, or None """
        for answers in reversed(self.attempts):
            if name in answers:
                return answers[name][0]
        return None
