""" Integer ranges of the configuration files of course repos: integers separated by commas, each
one alone, as a range first:last, both included, or as first: to the end, e.g. '2,4,10:15,20:'
is 2, 4, 10 to 15, and from 20 on. The keys of tests in the configuration file of a problem are
integer ranges of the numbers of its test cases, and the lines of the initial code that students
may edit will be too (#201). $defs/integer_ranges of tools/schemas/problem.schema.json has the same
syntax """

import re

# One integer or range. Up to 9 digits each, so int() never fails nor takes long
_RANGE = r' *[0-9]{1,9} *(?:: *(?:[0-9]{1,9} *)?)?'
# Integer ranges separated by commas, as the pattern of $defs/integer_ranges
PATTERN = re.compile(rf'{_RANGE}(?:,{_RANGE})*')
# Most characters of a text of integer ranges: a test of membership looks at every range, so a
# huge text (a configuration file may have 1 MiB) would slow every test case
MAX_LENGTH = 1000

class IntegerRanges:
    """ A set of integers written as integer ranges, e.g. IntegerRanges('2,4,10:') """

    def __init__(self, text: str):
        """ Parse the text. Raise ValueError if it is not a string of integer ranges of up to
        MAX_LENGTH characters, or a range ends before it starts (e.g. '9:5') """
        if not isinstance(text, str) or len(text) > MAX_LENGTH or not PATTERN.fullmatch(text):
            raise ValueError(text)
        # (first, last) of each range, with last None for a range without end
        self.ranges = []
        for part in text.split(','):
            first, colon, last = part.partition(':')
            first = int(first)
            last = int(last) if last.strip() else (None if colon else first)
            if last is not None and last < first:
                raise ValueError(text)
            self.ranges.append((first, last))

    def __contains__(self, number: int) -> bool:
        """ True if the number is in one of the ranges """
        return any(first <= number and (last is None or number <= last)
            for first, last in self.ranges)
