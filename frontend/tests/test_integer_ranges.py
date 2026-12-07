""" Integer ranges (problems/integer_ranges.py), and the keys of tests in the configuration file of
a problem, which are integer ranges of the numbers of its test cases """
import pytest

from problems.integer_ranges import MAX_LENGTH, IntegerRanges
from problems.problem_config import ProblemConfig

@pytest.mark.parametrize('text, inside, outside', [
    ('4', [4], [3, 5]),
    ('004', [4], [0, 40]),
    ('2,4,10:15', [2, 4, 10, 12, 15], [3, 9, 16]),
    ('20:', [20, 999_999_999, 10**12], [19]),
    (' 1 , 3 : 5 ,8: ', [1, 3, 5, 8, 100], [2, 6, 7]),
    ('7:7', [7], [6, 8]),
])
def test_integer_ranges(text, inside, outside):
    """ Integer ranges have integers alone, ranges with both ends included, and ranges without
    end, with spaces around their parts """
    ranges = IntegerRanges(text)
    assert all(number in ranges for number in inside)
    assert not any(number in ranges for number in outside)

@pytest.mark.parametrize('text', ['', ' ', 'default', '-1', '1:2:3', '3,,5', ':5', '1,', '9:5',
    '1234567890', '1.5', '٣', None, 4, '1,' * MAX_LENGTH + '1'])
def test_invalid_integer_ranges(text):
    """ Texts that are not integer ranges, ranges that end before they start, numbers of more
    than 9 digits, other digits than ASCII ones, and texts beyond MAX_LENGTH are rejected """
    with pytest.raises(ValueError):
        IntegerRanges(text)

def test_problem_config_ranges_of_tests():
    """ The keys of tests are integer ranges of the numbers of the test cases, applied after
    default in the order of the file, so the last key that has a test case wins """
    config = ProblemConfig(None)
    config.filename = 'info.yaml'
    config.interpret({ 'tests': { '11:': { 'hidden': True }, 'default': { 'points': 1 },
        '2,4,6,8,10:98': { 'hidden': True, 'points': 2 }, '099': { 'hidden': False },
        '200:': { 'points': 5 }, '9:5': {} } })
    assert config.test_fields('001') == { 'points': 1 }
    assert config.test_fields('004') == { 'points': 2, 'hidden': True }
    assert config.test_fields('011') == { 'points': 2, 'hidden': True }
    assert config.test_fields('099') == { 'points': 1, 'hidden': False }
    assert config.test_fields('150') == { 'points': 1, 'hidden': True }
    config.warn_unused_tests()
    assert [(code, params['test']) for code, params in config.warnings] == [
        ('invalid_test_key', '9:5'), ('unknown_test', '200:')]
