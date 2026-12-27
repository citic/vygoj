""" The requisites and corequisites of a course of a study plan, as the official documents of the
plans write them, by the codes of the courses: "CI-0130, CI-0131, CI-0132 o CI-0124". The commas
separate the ones that the student needs, all of them, "or" the alternatives of one of them, and
"and" the courses of an alternative, which bind tighter than "or". The database keeps them with a
sign for each word, "CI-0132 | CI-0124", so each user reads and writes them in their language. See
"Requisites" in design/readme.adoc """
import re
import typing

from flask_babel import gettext

# Longest requisites of a course, the size of their columns
MAX_REQUISITES_LENGTH = 300
# The words between the codes, in the languages of the interface, and the sign that is stored
AND_WORDS = ('&', 'and', 'y', 'e')
OR_WORDS = ('|', 'or', 'o', 'u')
# How the documents write that a course has none, e.g. ---
NO_REQUISITES = re.compile(r'[-–—\s]*')

class RequisiteError(ValueError):
    """ The text is not a list of codes """

def split_words(words: list, separators: tuple) -> list:
    """ Return the lists of words between the separators, whatever the case of these """
    parts = [[]]
    for word in words:
        if word.lower() in separators:
            parts.append([])
        else:
            parts[-1].append(word)
    return parts

def parse_requisites(text: str) -> list:
    """ Return the requisites of the text, all of them needed: a list of the alternatives of each
    one, which are lists of codes, e.g. [[['CI-0131']], [['CI-0132'], ['CI-0124']]]. Raise
    RequisiteError if a code is missing between the words """
    if NO_REQUISITES.fullmatch(text):
        return []
    requisites = [[[' '.join(code) for code in split_words(alternative, AND_WORDS)]
        for alternative in split_words(requisite.split(), OR_WORDS)]
        for requisite in re.split('[,;]', text.strip(' ,;.'))]
    if not all(all_codes(requisites)):
        raise RequisiteError(text)
    return requisites

def all_codes(requisites: list) -> list:
    """ Return the codes of the requisites, in order """
    return [code for alternatives in requisites for codes in alternatives for code in codes]

def write_requisites(requisites: list, and_word: str = AND_WORDS[0],
        or_word: str = OR_WORDS[0]) -> str:
    """ Return the text of the requisites with the given words between the codes, the signs of the
    database by default """
    return ', '.join(f' {or_word} '.join(f' {and_word} '.join(codes) for codes in alternatives)
        for alternatives in requisites)

def shown_requisites(text: str) -> str:
    """ Return the text of the database in the language of the user """
    return write_requisites(parse_requisites(text), gettext('and'), gettext('or'))

def change_codes(requisites: list, change: typing.Callable) -> list:
    """ Return the requisites with each code changed by the function """
    return [[[change(code) for code in codes] for codes in alternatives]
        for alternatives in requisites]

def rename_requisite(text: str, old_code: str, new_code: str) -> str:
    """ Return the text of the database with the new code of a course instead of the old one """
    return write_requisites(change_codes(parse_requisites(text),
        lambda code: new_code if code.lower() == old_code.lower() else code))

def is_requisite_code(code: str) -> bool:
    """ Return whether the requisites may have the code: it is not a list of them, nor has the words
    and signs that separate them """
    try:
        return parse_requisites(code) == [[[code]]]
    except RequisiteError:
        return False
