""" The texts of the requisites of the courses of the study plans (#246): how they are read, with
the words of both languages, and written (see "Requisites" in design/readme.adoc) """
import pytest

from degrees.requisites import (RequisiteError, all_codes, is_requisite_code, parse_requisites,
    rename_requisite, write_requisites)

@pytest.mark.parametrize('text, stored', [('', ''), ('---', ''), (' – ', ''),
    ('MA-0291', 'MA-0291'), ('MA-0291 o MA-0150', 'MA-0291 | MA-0150'),
    ('CI-0130, CI-0131, CI-0132 o CI-0124', 'CI-0130, CI-0131, CI-0132 | CI-0124'),
    ('MA-1002 y MA-1004 o MA-1004 y MA-1023 o MA-0232',
        'MA-1002 & MA-1004 | MA-1004 & MA-1023 | MA-0232'),
    ('A-1 AND B-1 Or C-1; D-1.', 'A-1 & B-1 | C-1, D-1'), ('EG-I,EG-II', 'EG-I, EG-II'),
    ('OPT- u RP-', 'OPT- | RP-'), ('MA 0291 or CI 0110', 'MA 0291 | CI 0110')])
def test_read_and_write(text, stored):
    """ The commas bind the least, and "and" the most, in both languages. The text of the database
    reads as itself """
    assert write_requisites(parse_requisites(text)) == stored
    assert write_requisites(parse_requisites(stored)) == stored

def test_structure():
    """ The requisites are lists of alternatives, which are lists of codes """
    parsed = parse_requisites('A-1, B-1 or C-1 and D-1')
    assert parsed == [[['A-1']], [['B-1'], ['C-1', 'D-1']]]
    assert all_codes(parsed) == ['A-1', 'B-1', 'C-1', 'D-1']
    assert write_requisites(parsed, 'y', 'o') == 'A-1, B-1 o C-1 y D-1'

@pytest.mark.parametrize('text', ['A-1,,B-1', 'A-1 or', 'or', 'and A-1', 'A-1 or and B-1', ',',
    'A-1 or, B-1'])
def test_missing_codes(text):
    """ A word or comma without a code beside it is an error """
    with pytest.raises(RequisiteError):
        parse_requisites(text)

def test_rename():
    """ Only the whole code changes, whatever its case """
    assert rename_requisite('A-1, a-1 | A-10', 'A-1', 'B-1') == 'B-1, B-1 | A-10'
    assert rename_requisite('', 'A-1', 'B-1') == ''

@pytest.mark.parametrize('code, valid', [('MA-0291', True), ('OPT-', True), ('MA 0291', True),
    ('A,B', False), ('A y B', False), ('e', False), ('--', False), ('A.', False), ('&', False)])
def test_codes(code, valid):
    """ The requisites cannot have a code with their separators """
    assert is_requisite_code(code) is valid
