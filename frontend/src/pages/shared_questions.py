""" The questions that two versions of a page share. For the students who take two sections of its
course at once (#244), their answers to a question in the section that they see also answer the one
of the other section, if both have the same items, options, and answer keys, whatever the commits
of the sections. For the professor who sees the page in the version of a section (#237), it takes
answers only if all its questions are the ones of the last version. See "Work in both sections" and
"Version of a section" in design/readme.adoc """
import vyg
from pages.page_changes import item_changes
from pages.questions import PageQuestions

# The settings of a bank that change which questions a user gets, or how they are graded
GRADED_SETTINGS = ('choose', 'points', 'attempts', 'survey', 'anonymous')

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
    return other if same_items(question, other) else None

def same_items(question: vyg.Question, other: vyg.Question) -> bool:
    """ True if both versions of a question have the same items, options, and answer keys, so an
    answer means the same and gets the same score in both """
    return (set(question.items) == set(other.items)
        and not any(item_changes(question, other, name) for name in question.items))

def same_questions(page: vyg.Page, other: vyg.Page) -> bool:
    """ True if both versions of a page draw the same questions for a user and grade them the
    same, so the answers to one of them are the ones of the other. Other texts of the page or of
    its questions do not count """
    return page is other or (len(page.banks) == len(other.banks)
        and all(map(same_bank, page.banks, other.banks)))

def same_bank(bank: vyg.QuestionBank, other: vyg.QuestionBank) -> bool:
    """ True if both versions of a bank have the same settings (GRADED_SETTINGS) and questions, in
    the same order, which the draw follows """
    return (all(getattr(bank, name) == getattr(other, name) for name in GRADED_SETTINGS)
        and [question.name for question in bank.questions]
            == [question.name for question in other.questions]
        and all(map(same_items, bank.questions, other.questions)))
