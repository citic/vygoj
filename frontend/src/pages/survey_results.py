""" The results of the surveys of a page for a professor (banks with the survey option): how many
students of the sections that they teach chose each option or category of each item of its
questions, and, unless the survey is anonymous, what each student answered """
import string

import markupsafe
from flask_babel import gettext

import vyg
from db import db
from pages.answer import Answer
from users import User

# Fewest students who answered a question of an anonymous survey for its professor to see its
# totals: with one, the totals would tell their answer. More would not hide the students either
# when all of them choose the same category
ANONYMOUS_MIN_ANSWERS = 2

def survey_results(page: vyg.Page, section_codes: list) -> list:
    """ Return the results of each bank of the page in the sections of the given codes, the ones
    that the professor teaches, in the order of the page, None for the banks that are not
    surveys """
    if not any(bank.survey for bank in page.banks):
        return [None] * len(page.banks)
    answers = student_answers(page, section_codes)
    names = student_names({user_id for students in answers.values() for user_id, _ in students})
    return [[question_results(bank, question, answers.get(question.name, {}), names)
            for question in bank.questions] if bank.survey else None
        for bank in page.banks]

def student_answers(page: vyg.Page, section_codes: list) -> dict:
    """ Return the answers of the students of the sections of the given codes to the questions of
    the page, from their last attempt, as {question: {(user_id, section_code): {item: value}}}. The
    answers without a section, e.g. of the professor, do not count """
    rows = db.session.execute(db.select(Answer.question, Answer.user_id, Answer.section_code,
        Answer.item, Answer.value).where(Answer.course == page.get_course().name,
            Answer.page == page.name, Answer.section_code.in_(section_codes))
        .order_by(Answer.attempt))
    answers = {}
    for question, user_id, section_code, item, value in rows:
        answers.setdefault(question, {}).setdefault((user_id, section_code), {})[item] = value
    return answers

def student_names(user_ids: set) -> dict:
    """ Return the full name of each user of the given ids, or their username without it """
    if not user_ids:
        return {}
    rows = db.session.execute(db.select(User.id, User.fullname, User.username)
        .where(User.id.in_(user_ids)))
    return { user_id: fullname or username for user_id, fullname, username in rows }

def question_results(bank: vyg.QuestionBank, question: vyg.Question, answers: dict,
        names: dict) -> dict:
    """ Return the results of the question of the survey bank with the given answers of its
    students ({(user_id, section_code): {item: value}}): how many answered it, its tables of
    totals, one per single choice or matrix, and, unless the bank is anonymous, the answers of
    each student. An anonymous question with fewer than ANONYMOUS_MIN_ANSWERS answers shows only
    how many """
    count = len(answers)
    hidden = bank.anonymous and count < ANONYMOUS_MIN_ANSWERS
    tables = [] if hidden else [part_totals(question, part, answers) for part in question.parts
        if 'item' in part or 'matrix' in part]
    students = [] if bank.anonymous else sorted(({
        'name': names.get(user_id, ''),
        'section_code': section_code,
        'values': [value_text(question, name, values.get(name)) for name in question.items],
    } for (user_id, section_code), values in answers.items()),
        key=lambda student: (student['section_code'], student['name']))
    return {'question': question.name, 'count': count, 'hidden': hidden,
        'minimum': ANONYMOUS_MIN_ANSWERS, 'tables': tables, 'items': list(question.items),
        'students': students}

def part_totals(question: vyg.Question, part: dict, answers: dict) -> dict:
    """ Return the totals of a single choice or of a matrix of the question with the given
    answers: its options or categories (None for yes and no), and how many students chose each
    one for each item of the matrix (lettered from a), or for the single choice """
    if 'item' in part:
        names = [part['item']]
        categories = [option['html'] for option in question.items[part['item']]['options']]
    else:
        names = part['matrix']
        categories = part['categories']
    count = len(categories) if categories is not None else 2
    return {
        'categories': categories,
        'rows': [{
            'letter': letter if 'matrix' in part else '',
            'html': question.items[name]['html'] if 'matrix' in part else '',
            'counts': [sum(values.get(name) == str(position) for values in answers.values())
                for position in range(1, count + 1)],
        } for letter, name in zip(string.ascii_lowercase, names)],
    }

def value_text(question: vyg.Question, name: str, value: str | None) -> str:
    """ Return the HTML of the option or category of the given value (its position) of the item
    of the given name of the question, or an empty text if it has none """
    item = question.items[name]
    choices = ([option['html'] for option in item['options']] if item['kind'] == 'choice'
        else item['categories']
        or [str(markupsafe.escape(text)) for text in (gettext('Yes'), gettext('No'))])
    position = int(value) if value and value.isdigit() else 0
    return choices[position - 1] if 1 <= position <= len(choices) else ''
