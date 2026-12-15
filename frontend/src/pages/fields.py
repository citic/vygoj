""" The fields of the questions of pages, where students write their answers: number:[4:5,8], a
number in some ranges, and text:[rewind,fseek,similarity=80%], a text similar to one of some texts.
Their answer keys score the values of students from 0 to 1, and tell the right answer when the
question closes. The professor writes them in AsciiDoc (questions_block.rb), so their texts are
read back from the substitutions of asciidoctor (asciidoc_text()) """
import decimal
import difflib
import html
import re
import unicodedata

# Most numbers or ranges of a number field, and texts of a text field: each value of a student is
# compared with every text, and difflib.SequenceMatcher takes a time quadratic in their lengths
MAX_FIELD_VALUES = 20
# Most characters of a text of a field, of the professor or of a student
MAX_TEXT_LENGTH = 200
# Most characters of a number of a student, e.g. -3.14159
MAX_NUMBER_LENGTH = 64

# A number of a range of a number field: an integer or a decimal, maybe negative, e.g. -1.5. Up
# to 30 digits, so Decimal never takes long
_NUMBER = r'-?(?:[0-9]{1,30}(?:\.[0-9]{1,30})?|\.[0-9]{1,30})'
# A range of a number field: a number alone, or first:last, both included, first: from it on, or
# :last up to it, e.g. 4:5, 0:, or :10
RANGE_PATTERN = re.compile(rf' *(?P<first>{_NUMBER})? *(?P<colon>:)? *(?P<last>{_NUMBER})? *')
# A number of a student, with a point or a comma as the decimal separator, e.g. 3.14 or 3,14, and
# maybe the sign minus of Unicode (−), which some keyboards write
STUDENT_NUMBER_PATTERN = re.compile(r'[+\-−]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)')

# Entities that the replacements of asciidoctor write in the texts of fields, and the text that
# the professor wrote, e.g. p->next becomes p&#8594;next (the attributes of inline macros take the
# substitutions of their paragraph). The texts in their own Unicode characters, e.g. →, stay
REPLACEMENTS = {
    '&#8201;&#8212;&#8201;': ' -- ', '&#8212;&#8203;': '--', '&#8230;&#8203;': '...',
    '&#8217;': "'", '&#8594;': '->', '&#8658;': '=>', '&#8592;': '<-', '&#8656;': '<=',
    '&#169;': '(C)', '&#174;': '(R)', '&#8482;': '(TM)',
}
REPLACEMENT_PATTERN = re.compile('|'.join(map(re.escape, REPLACEMENTS)))

def asciidoc_text(value: str) -> str | None:
    """ Return the text that the professor wrote in a value of a field, given as asciidoctor wrote
    it: with its special characters as entities and the replacements of asciidoctor, or None if
    it has formatting, e.g. <em> of __init__, which the professor must write between + signs, or
    the marks of passthroughs that were not restored """
    if '<' in value or '\u0096' in value:
        return None
    return html.unescape(REPLACEMENT_PATTERN.sub(lambda match: REPLACEMENTS[match[0]], value))

def normal_text(text: str) -> str | None:
    """ Return the text in the normal form that fields store and compare: its characters composed
    (NFC), and its spaces trimmed and collapsed, or None if it is empty, longer than
    MAX_TEXT_LENGTH, or has control characters, which the database may refuse (e.g. NUL) """
    text = ' '.join(unicodedata.normalize('NFC', text).split())
    if not text or len(text) > MAX_TEXT_LENGTH or any(unicodedata.category(character) == 'Cc'
            for character in text):
        return None
    return text

def student_number(text: str) -> str | None:
    """ Return the number that a student wrote in a field as fields store it, with a point and
    without the sign plus, e.g. 3.14 for '3,14 ', or None if it is not a number """
    text = text.strip()
    if len(text) > MAX_NUMBER_LENGTH or not STUDENT_NUMBER_PATTERN.fullmatch(text):
        return None
    return text.replace(',', '.').replace('−', '-').removeprefix('+')

class NumberField:
    """ The answer key of a number field: the numbers and ranges of right numbers """

    def __init__(self, values: list):
        """ Read the given ranges, e.g. ['4:5', '8']. Raise ValueError if there are none or more
        than MAX_FIELD_VALUES, or one is not a range, e.g. 5:4 """
        if not 0 < len(values) <= MAX_FIELD_VALUES:
            raise ValueError('a number field needs 1 to 20 ranges')
        # (first, last) of each range, Decimal or None without that end
        self.ranges = []
        for value in values:
            match = RANGE_PATTERN.fullmatch(value)
            if not match or not (match['first'] or match['last']):
                raise ValueError(value)
            first = decimal.Decimal(match['first']) if match['first'] else None
            last = decimal.Decimal(match['last']) if match['last'] else None
            if not match['colon']:
                # A number alone, not two numbers without a colon, e.g. 4 5
                if match['last']:
                    raise ValueError(value)
                last = first
            elif first is not None and last is not None and last < first:
                raise ValueError(value)
            self.ranges.append((first, last))

    def __eq__(self, other) -> bool:
        """ True if the other answer key is a number field with the same ranges """
        return isinstance(other, NumberField) and self.ranges == other.ranges

    def score(self, value: str) -> float:
        """ Return the score of a number of a student (student_number()): 1 if it is in a range,
        or else 0 """
        try:
            number = decimal.Decimal(value)
        except decimal.InvalidOperation:
            return 0.0
        return 1.0 if any((first is None or first <= number) and (last is None or number <= last)
            for first, last in self.ranges) else 0.0

    def answer(self) -> str:
        """ Return the right numbers for the student, e.g. 8, or [4, 5] ∪ {8} for several ranges,
        and [0, ∞) or (-∞, 10] for ranges without an end """
        singles = [str(first) for first, last in self.ranges if first is not None and first == last]
        if len(self.ranges) == 1 and singles:
            return singles[0]
        intervals = [f'{"(-∞" if first is None else f"[{first}"}, '
            f'{"∞)" if last is None else f"{last}]"}'
            for first, last in self.ranges if first is None or first != last]
        return ' ∪ '.join(intervals + ([f'{{{", ".join(singles)}}}'] if singles else []))

    def key(self) -> str:
        """ Return the whole answer key for the professor: every right number (answer()) """
        return self.answer()

class TextField:
    """ The answer key of a text field: the right texts, and how similar to one of them a text of
    a student must be to be right """

    def __init__(self, texts: list, similarity: float = 1.0, case_sensitive: bool = False):
        """ Take the given texts (normal_text()), the first one the answer shown to students, the
        similarity from 0 to 1 that a right text must reach, and whether uppercase and lowercase
        differ. Raise ValueError if there are no texts or more than MAX_FIELD_VALUES """
        if not 0 < len(texts) <= MAX_FIELD_VALUES:
            raise ValueError('a text field needs 1 to 20 texts')
        self.texts = texts
        self.similarity = similarity
        self.case_sensitive = case_sensitive
        self.compared = [self.comparable(text) for text in texts]

    def __eq__(self, other) -> bool:
        """ True if the other answer key is a text field with the same texts, similarity, and
        case """
        return isinstance(other, TextField) and ((self.texts, self.similarity, self.case_sensitive)
            == (other.texts, other.similarity, other.case_sensitive))

    def comparable(self, text: str) -> str:
        """ Return the text as it is compared: in lowercase, unless the field tells uppercase from
        lowercase """
        return text if self.case_sensitive else text.casefold()

    def score(self, value: str) -> float:
        """ Return the score of a text of a student (normal_text()): its best similarity with a
        right text (the ratio of difflib.SequenceMatcher, from 0 to 1), or 0 if it is less than
        the similarity of the field """
        text = self.comparable(value)
        best = max(difflib.SequenceMatcher(None, text, right, autojunk=False).ratio()
            for right in self.compared)
        return best if best >= self.similarity else 0.0

    def answer(self) -> str:
        """ Return the right text for the student: the first one """
        return self.texts[0]

    def key(self) -> str:
        """ Return the whole answer key for the professor: every right text, separated by |, with
        the similarity that a text must reach if it is less than 100%, e.g. rewind | fseek (80%),
        and Aa if uppercase and lowercase differ, as the editors mark their searches """
        similarity = f' ({round(self.similarity * 100)}%)' if self.similarity < 1 else ''
        case = ' (Aa)' if self.case_sensitive else ''
        return f'{" | ".join(self.texts)}{similarity}{case}'
