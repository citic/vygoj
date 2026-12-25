""" The questions that two versions of a page share, for the students who take two sections of its
course at once (#244): their answers to a question in the section that they see also answer the one
of the other section, if both have the same items, options, and answer keys, whatever the commits
of the sections. See "Work in both sections" in design/readme.adoc """
import vyg
from pages.page_changes import item_changes
from pages.questions import PageQuestions

def open_questions(questions: PageQuestions) -> list:
    """ Return the questions drawn for the user that take more answers, in the order of the page """
    return [state.question for state in questions.states.values() if not state.closed()]

def shared_question(question: vyg.Question, questions: PageQuestions,
        others: PageQuestions) -> vyg.Question | None:
    """ Return the question of the page of the other section (others) that takes the answers of the
    user to the given one of their page (questions): the one of the same name, if it is graded the
    same, it was drawn for the user, and it is open there, or else None. Their points and attempts
    may differ, as each section grades the answers with its own. The answers of an anonymous survey
    never go to one that is not, which would tell the professor who gave them """
    bank = questions.state(question).bank
    other_bank, other = others.page.find_question(question.name)
    if not other or not others.is_drawn(other) or others.state(other).closed():
        return None
    if (bank.survey, bank.anonymous) != (other_bank.survey, other_bank.anonymous):
        return None
    if set(question.items) != set(other.items):
        return None
    changed = any(item_changes(question, other, name) for name in question.items)
    return None if changed else other
