""" Questions asked to students """
from vyg.activity import Activity
from vyg.material import Material


class Question(Activity, material_type='question'):
    """ A question is a request for information from students. If student matches the right answer,
    s/he gains points. Questions have items, what students answer. Each item has its own kind,
    text, and answer. The questions of the banks of a page (vyg.QuestionBank) are named by their id
    in the page, and have no parent: they are not materials of the course """
    def __init__(self, json_dict: dict, parent: Material):
        """ Construct this object getting values from the given dictionary """
        super().__init__(json_dict, parent)
        # Sections may include a short description. For large text nest a Page object
        self.text = json_dict.get('text', '')
        # The text of the question in order, as parts: {'html': ...}, HTML of the page,
        # {'item': name}, where students answer that item, or {'matrix': [names], 'categories':
        # [...]}, a table of items that share their categories
        self.parts = []
        # What students answer, by name, e.g. {'cursor_count': {'kind': 'choice', 'options': []}}.
        # An item is named as its question if it is the only one. A single choice is one item,
        # whose options are {'html': ..., 'blocks': ...}: the text of each one and the blocks
        # attached to it, in the order of the page. Its value is the position of an option, from
        # 1, as the values of an enumeration of C. A field is one item too, of the kind number or
        # text, whose value is the text that the student writes in it. Each item of a matrix is a
        # single choice of the categories of its matrix: {'kind': 'matrix', 'html': ...,
        # 'blocks': ..., 'categories': [...]}, the HTML of each category, the same list for the
        # items of a matrix, or None for the categories yes and no of a multiple selection
        self.items = {}
        # The answer keys, the right value of each item by name (the position of the right option
        # of a single choice or of the right category of an item of a matrix, or the answer key of
        # a field, which scores the values, or None in a survey, which has no right answers), and
        # the explanation of the question, shown when it closes. Private, so to_json() never
        # serializes them: they must never reach the browser
        self._answers = {}
        self._feedback = ''
        # The explanation of each option of each single choice by name, shown when a student
        # chooses it, or an empty text, e.g. {'cursor_count': ['<p>No...</p>', '', '']}
        self._option_feedback = {}
        # The explanation of each item of a matrix by name, shown when the question closes, or an
        # empty text
        self._item_feedback = {}

    def add_html(self, html: str):
        """ Append HTML to the text of the question """
        self.parts.append({'html': html})

    def add_choice(self, name: str, options: list, right: int | None, feedback: list):
        """ Append a single choice to the text of the question: an item of the given name with the
        given options ({'html': ..., 'blocks': ...}), where the option at the position right (from
        1) is the right one (None in a survey), and feedback has the explanation of each option """
        self.parts.append({'item': name})
        self.items[name] = {'kind': 'choice', 'options': options}
        self._answers[name] = right
        self._option_feedback[name] = feedback

    def add_field(self, name: str, kind: str, key):
        """ Append a field to the text of the question: an item of the given name and kind (number
        or text), with the given answer key, an object whose score() scores the values of students
        from 0 to 1, and answer() tells the right answer """
        self.parts.append({'item': name})
        self.items[name] = {'kind': kind}
        self._answers[name] = key

    def add_matrix(self, names: list, texts: list, categories: list | None, rights: list,
            feedback: list):
        """ Append a matrix to the text of the question: items of the given names and texts
        ({'html': ..., 'blocks': ...}) that share the given categories (the HTML of each one, or
        None for yes and no), with the position of the right category of each item (from 1, or
        None in a survey), and the explanation of each item """
        self.parts.append({'matrix': names, 'categories': categories})
        for name, text, right, explanation in zip(names, texts, rights, feedback):
            self.items[name] = {'kind': 'matrix', 'html': text['html'], 'blocks': text['blocks'],
                'categories': categories}
            self._answers[name] = right
            self._item_feedback[name] = explanation

    def right_value(self, name: str):
        """ Return the right value of the item of the given name: the position of the right
        option of a single choice or of the right category of an item of a matrix, the answer key
        of a field, or None in a survey """
        return self._answers[name]

    def option_feedback(self, name: str, position: int) -> str:
        """ Return the explanation of the option at the given position (from 1) of the single
        choice of the given name, or an empty text """
        return self._option_feedback[name][position - 1]

    def item_feedback(self, name: str) -> str:
        """ Return the explanation of the item of a matrix of the given name, or an empty text """
        return self._item_feedback.get(name, '')

    def get_feedback(self) -> str:
        """ Return the explanation of the question, shown when it closes, or an empty text """
        return self._feedback

    def set_feedback(self, feedback: str):
        """ Set the explanation of the question, in HTML """
        self._feedback = feedback
