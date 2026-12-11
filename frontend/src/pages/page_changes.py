""" The changes of the questions of pages between the version of a course that its sections show
and the last pull, which would affect the answers that their students already gave: questions
and items that disappear, items of another kind, options or categories reordered or with other
texts, items of matrices named by their position with other texts, and other answer keys. The
answers keep the names of questions and items, and the positions of options, so a change of them
does not change the stored answers, but it hides them or changes their meaning. The professor of
the course sees them in the last version of the page, and before updating a section """
import html
import re

from flask import current_app as app
from flask_babel import ngettext

import vyg
from courses.course_controller import CourseController
from courses.course_section import CourseSection, section_code
from courses.repo_course import RepoCourse
from db import db
from pages.answer import Answer
from pages.page_loader import PageLoader
from repos.git_repo import GitError

# A tag of sanitized HTML, where < and > only delimit tags
TAG_PATTERN = re.compile('<[^>]*>')

def plain_text(text: str) -> str:
    """ Return the text of the given HTML without tags, entities, nor repeated spaces, to compare
    the texts of two versions of an option """
    return ' '.join(html.unescape(TAG_PATTERN.sub(' ', text)).split())

def option_texts(item: dict) -> list | None:
    """ Return the texts of the options of a single choice, or of the categories of an item of a
    matrix (yes and no for a multiple selection), or None for a field """
    if item['kind'] == 'choice':
        return [plain_text(option['html']) for option in item['options']]
    if item['kind'] == 'matrix':
        return (list(map(plain_text, item['categories'])) if item['categories'] is not None
            else ['yes', 'no'])
    return None

def item_label(question: vyg.Question, name: str) -> str:
    """ Return the label of the item of the given name of the question for the professor: its
    question, if it is named after it, or else question.item, e.g. complexity.read """
    return question.name if name == question.name else f'{question.name}.{name}'

def item_changes(old: vyg.Question, new: vyg.Question, name: str) -> list:
    """ Return the changes of the item of the given name from the old version of its question to
    the new one, as (code, params) of material_warnings.py """
    old_item, new_item = old.items[name], new.items[name]
    params = {'item': item_label(old, name)}
    if old_item['kind'] != new_item['kind']:
        return [('item_kind_changed', params)]
    changes = []
    old_texts, new_texts = option_texts(old_item), option_texts(new_item)
    if old_texts != new_texts:
        if sorted(old_texts) == sorted(new_texts):
            # The answer key moved with its option, so it is not another change
            return [('options_reordered', params)]
        if len(new_texts) < len(old_texts):
            changes.append(('options_removed', params))
        else:
            positions = [str(position) for position, (old_text, new_text)
                in enumerate(zip(old_texts, new_texts), 1) if old_text != new_text]
            changes.append(('options_changed', {**params, 'positions': ', '.join(positions)}))
    # An item of a matrix without name takes its position: another text there may be another item
    if (old_item['kind'] == 'matrix' and name.isdigit()
            and plain_text(old_item['html']) != plain_text(new_item['html'])):
        changes.append(('item_text_changed', params))
    if old.right_value(name) != new.right_value(name):
        changes.append(('answer_changed', params))
    return changes

def question_changes(old: vyg.Page, new: vyg.Page, answered: dict) -> list:
    """ Return the changes of the questions of the old version of the page to the new one that
    affect the given items that students answered ({question: {item}}), as (code, params) of
    material_warnings.py, in the order of the old version. Answers of questions or items that
    the old version does not have, e.g. of an older one, are not compared """
    changes = []
    for old_question in (question for bank in old.banks for question in bank.questions):
        items = answered.get(old_question.name)
        if not items:
            continue
        _, new_question = new.find_question(old_question.name)
        if new_question is None:
            changes.append(('question_removed', {'question': old_question.name}))
            continue
        for item in (name for name in old_question.items if name in items):
            if item in new_question.items:
                changes += item_changes(old_question, new_question, item)
            else:
                changes.append(('item_removed', {'item': item_label(old_question, item)}))
    return changes

def merge_items(answered: list) -> dict:
    """ Return the items of the given answered items of several sections ({question: {item}}),
    as {question: {item}} """
    merged = {}
    for items in answered:
        for question, names in items.items():
            merged.setdefault(question, set()).update(names)
    return merged

def sections_text(sections: list) -> str:
    """ Return the text of the given sections for the professor, e.g. sections 001, 002 """
    numbers = sorted(section.padded_number() for section in sections)
    return ngettext('section %(numbers)s', 'sections %(numbers)s', len(numbers),
        numbers=', '.join(numbers))

def load_page(course: vyg.Course | None, name: str) -> vyg.Page | None:
    """ Return the page of the given name of the version of a course with its file loaded, or
    None if that version has no such page. Raise GitError if git fails """
    page = course.find_symbol(name) if course else None
    return PageLoader.load(page) if isinstance(page, vyg.Page) else None

def version_changes(page: vyg.Page) -> list:
    """ Return the changes from the versions of the page that the sections of its course show to
    the given one, the last version, which its professor sees, that affect the answers of their
    students, as (code, params) of material_warnings.py, with the numbers of the sections whose
    students answered. A version that git cannot read is not compared """
    course = page.get_course()
    repo_course = RepoCourse.find(course.name)
    if not repo_course:
        return []
    sections = {}
    for section in db.session.scalars(db.select(CourseSection)
            .where(CourseSection.course_id == repo_course.id)):
        if section.commit != course.commit:
            sections.setdefault(section.commit, []).append(section)
    changes = []
    for shown in sections.values():
        answered = Answer.answered_items(course.name, page.name, list(map(section_code, shown)))
        if not answered:
            continue
        try:
            old = load_page(CourseController.load_course(repo_course, shown[0]), page.name)
        except GitError:
            app.logger.exception('could not compare the page %s of %s', page.name, course.name)
            continue
        # Only the sections whose students answered, with the items that any of them answered
        numbers = sections_text([section for section in shown
            if section_code(section) in answered])
        answered = merge_items(answered.values())
        changes += [(code, {**params, 'sections': numbers})
            for code, params in question_changes(old, page, answered)] if old else []
    return changes

def section_changes(section: CourseSection) -> list | None:
    """ Return the changes of the pages whose questions students of the section answered, from
    the version of the course that it shows to the last pull, as [(page, [(code, params)])] of
    material_warnings.py, only the pages with changes, or None if git cannot read a version """
    repo_course = section.course
    answered_pages = Answer.answered_pages(repo_course.name, section_code(section))
    if not answered_pages:
        return []
    old_course = CourseController.load_course(repo_course, section)
    new_course = CourseController.load_course(repo_course)
    if not old_course or not new_course:
        return None
    number = sections_text([section])
    changes = []
    try:
        for name in answered_pages:
            old = load_page(old_course, name)
            if not old:
                continue
            new = load_page(new_course, name)
            answered = merge_items(Answer.answered_items(repo_course.name, name,
                [section_code(section)]).values())
            page_changes = ([('page_removed', {})] if new is None
                else question_changes(old, new, answered))
            if page_changes:
                changes.append((name, [(code, {**params, 'sections': number})
                    for code, params in page_changes]))
    except GitError:
        app.logger.exception('could not compare the pages of %s', repo_course.name)
        return None
    return changes
