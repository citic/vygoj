""" The answers of students to the questions of the pages of courses, a row per variable and
attempt, and the state of each question for a student that they give: attempts, scores, grade,
and whether it is closed """
import vyg
from db import db

# Longest value of a variable, in characters, e.g. the position of an option of a single choice,
# or the text of a field, of up to MAX_TEXT_LENGTH characters (pages/fields.py)
MAX_VALUE_LENGTH = 256

class Answer(db.Model):
    """ The value that a student gave to a variable of a question of a page in an attempt, and its
    score. The rows of a question are its attempts, numbered from 1 """
    __tablename__ = 'answers'
    # An attempt answers each variable once, so two requests of the same attempt (e.g. from two
    # tabs) cannot both store it. Its index finds the answers of a user in a page too
    __table_args__ = (db.UniqueConstraint('user_id', 'course', 'section_code', 'page', 'question',
        'variable', 'attempt', name='answers_attempt_key'),)
    id = db.Column(db.Integer, primary_key=True)
    # The student. Deleting the user deletes their answers
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    # Names of the course and the page, as in vygoj.json, e.g. 'CI0112' and 'file_concept', and
    # the code of the section of the student (NO_SECTION_CODE outside a section), so a student
    # who repeats the course in another section starts again, as the branches of the student repo
    course = db.Column(db.String(64), nullable=False)
    section_code = db.Column(db.String(10), nullable=False)
    page = db.Column(db.String(64), nullable=False)
    # Id of the question in the page, e.g. 'cursor_count', and name of the variable in it, the id
    # of the question if it has only one
    question = db.Column(db.String(64), nullable=False)
    variable = db.Column(db.String(64), nullable=False)
    # Number of the attempt, from 1
    attempt = db.Column(db.Integer, nullable=False)
    # The value given, as text: the position of the option in the page (from 1) of a single
    # choice, or the number or text of a field, in normal form (pages/fields.py)
    value = db.Column(db.String(MAX_VALUE_LENGTH), nullable=False)
    # Score of the value, from 0 (wrong) to 1 (right), e.g. 0.9 for a text 90% similar to a right
    # one, which is right too
    score = db.Column(db.Float, nullable=False)
    # When it was answered
    time = db.Column(db.DateTime(timezone=True), nullable=False)

    @staticmethod
    def load(user_id: int, course: str, section_code: str, page: str) -> dict:
        """ Return the answers of the user to the questions of the page of the course in the
        section of the given code, as {question: {attempt: {variable: (value, score)}}} """
        rows = db.session.execute(db.select(Answer.question, Answer.attempt, Answer.variable,
            Answer.value, Answer.score).filter_by(user_id=user_id, course=course,
            section_code=section_code, page=page))
        answers = {}
        for question, attempt, variable, value, score in rows:
            answers.setdefault(question, {}).setdefault(attempt, {})[variable] = (value, score)
        return answers

class QuestionState:
    """ The state of a question of a bank for a student, from their answers: the attempts used,
    the score of each attempt, the variables answered right, with a score more than 0, which are
    locked, and the values that failed, with a score of 0, e.g. the wrong options of a single
    choice, which are disabled. A text similar enough to a right one is right, with its
    similarity as its score. Only the variables of the question count: the answers of a renamed
    variable stay in the database, but they are not shown nor counted """

    def __init__(self, bank: vyg.QuestionBank, question: vyg.Question, attempts: dict):
        """ Make the state of the question of the bank with its answers, as {attempt: {variable:
        (value, score)}} (Answer.load()) """
        self.bank = bank
        self.question = question
        # The answers of each attempt by its number, and in order
        self.answers = attempts
        self.attempts = [attempts[number] for number in sorted(attempts)]
        # The right value of each variable answered right, and its score, by name
        self.right = {}
        self.right_scores = {}
        # The values of each variable that failed, by name
        self.wrong = { name: set() for name in question.variables }
        for answers in self.attempts:
            for name, (value, score) in answers.items():
                if name not in question.variables:
                    continue
                if score > 0:
                    self.right[name] = value
                    self.right_scores[name] = score
                else:
                    self.wrong[name].add(value)

    def used(self) -> int:
        """ Return the number of attempts used """
        return len(self.attempts)

    def next_attempt(self) -> int:
        """ Return the number of the next attempt """
        return self.used() + 1

    def solved(self) -> bool:
        """ True if every variable was answered right """
        return len(self.right) == len(self.question.variables)

    def closed(self) -> bool:
        """ True if the question takes no more attempts: it is solved, or its attempts ran out """
        return self.solved() or self.used() >= self.bank.attempts

    def attempt_score(self, number: int) -> float:
        """ Return the score of the attempt of the given number (from 1), the average of the
        scores of the variables of the question, 0 for the ones not answered """
        answers = self.attempts[number - 1]
        return sum(answers[name][1] if name in answers else 0
            for name in self.question.variables) / len(self.question.variables)

    def grade(self) -> float:
        """ Return the points that the question earned: its best attempt, where the attempt i
        with score s earns s × P / i, P the points of the question """
        return max((self.attempt_score(number) * self.bank.points / number
            for number in range(1, self.used() + 1)), default=0)

    def last_value(self, name: str) -> str | None:
        """ Return the last value given to the variable of the given name, or None """
        for answers in reversed(self.attempts):
            if name in answers:
                return answers[name][0]
        return None
