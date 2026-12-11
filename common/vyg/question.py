""" Questions asked to students """
from vyg.activity import Activity
from vyg.material import Material


class Question(Activity, material_type='question'):
    """ A question is a request for information from students. If student matches the right answer,
    s/he gains points. Questions have variables. Each variable has its own type, text, and answer.
    The questions of the banks of a page (vyg.QuestionBank) are named by their id in the page, and
    have no parent: they are not materials of the course """
    def __init__(self, json_dict: dict, parent: Material):
        """ Construct this object getting values from the given dictionary """
        super().__init__(json_dict, parent)
        # Sections may include a short description. For large text nest a Page object
        self.text = json_dict.get('text', '')
        # The text of the question in order, as parts: {'html': ...}, HTML of the page, or
        # {'variable': name}, where students answer that variable
        self.parts = []
        # What students answer, by name, e.g. {'cursor_count': {'kind': 'choice', 'options': []}}.
        # A single choice is one variable, named as its question if it is the only one, whose
        # options are {'html': ..., 'blocks': ...}: the text of each one and the blocks attached to
        # it, in the order of the page. Its value is the position of an option, from 1, as the
        # values of an enumeration of C
        self.variables = {}
        # The answer keys, the right value of each variable by name, and the explanation of the
        # question, shown when it closes. Private, so to_json() never serializes them: they must
        # never reach the browser
        self._answers = {}
        self._feedback = ''
        # The explanation of each option of each single choice by name, shown when a student
        # chooses it, or an empty text, e.g. {'cursor_count': ['<p>No...</p>', '', '']}
        self._option_feedback = {}

    def add_html(self, html: str):
        """ Append HTML to the text of the question """
        self.parts.append({'html': html})

    def add_choice(self, name: str, options: list, right: int, feedback: list):
        """ Append a single choice to the text of the question: a variable of the given name with
        the given options ({'html': ..., 'blocks': ...}), where the option at the position right
        (from 1) is the right one, and feedback has the explanation of each option """
        self.parts.append({'variable': name})
        self.variables[name] = {'kind': 'choice', 'options': options}
        self._answers[name] = right
        self._option_feedback[name] = feedback

    def right_value(self, name: str):
        """ Return the right value of the variable of the given name, e.g. the position of the
        right option of a single choice """
        return self._answers[name]

    def option_feedback(self, name: str, position: int) -> str:
        """ Return the explanation of the option at the given position (from 1) of the single
        choice of the given name, or an empty text """
        return self._option_feedback[name][position - 1]

    def get_feedback(self) -> str:
        """ Return the explanation of the question, shown when it closes, or an empty text """
        return self._feedback

    def set_feedback(self, feedback: str):
        """ Set the explanation of the question, in HTML """
        self._feedback = feedback
