""" Pages of a course """
import posixpath

from vyg.material import Material
from vyg.resource import Resource


class Page(Resource, material_type='page'):
    """ A page is a material written in a file of the course repo, in AsciiDoc, Markdown, or HTML:
    text, images, videos, and in AsciiDoc banks of questions, which students answer for points,
    e.g. a lesson. The contents of the course list it among the problems. After its description,
    other materials can be nested """
    def __init__(self, json_dict: dict, parent: Material):
        """ Construct this object getting values from the given dictionary """
        super().__init__(json_dict, parent)
        # The file of the page, relative to the folder of its parent, e.g.
        # '_lessons/file_concept.adoc'. The folder of the file is the folder of the page: the
        # files that it includes and its images and videos are relative to it, so several pages
        # may share a folder
        self.file = Page.entry_file(json_dict)
        # Codes of the concepts of the concept map of the course that the page teaches or asks
        # about: the ones of its entry, and the frontend adds the :concepts: attribute of its
        # AsciiDoc file when it loads the page
        self.concepts = json_dict.get('concepts', [])
        # Weight of the page among the graded materials of its course, as the one of an Activity
        self.weight = json_dict.get('weight')
        # The content of the page in HTML, which the frontend converts from its file when it loads
        # the page, in parts around its banks of questions: the HTML before the first bank, between
        # each two banks, and after the last one. A page without banks has one part
        self.content_parts = ['']
        # The banks of questions of the page (vyg.QuestionBank), which the frontend reads from its
        # file, in the order of the page
        self.banks = []
        # Title in the heading that starts the content, which the frontend takes out of it when
        # it loads the page, e.g. 'Concepto de archivo'. Empty if the content has none
        self.content_title = ''
        # True when the frontend already loaded the file of the page
        self.file_loaded = False

    def default_name(self, json_dict: dict) -> str:
        """ A page without name is named after its file, without folders nor extension, e.g.
        file_concept for _lessons/file_concept.adoc """
        return posixpath.splitext(posixpath.basename(Page.entry_file(json_dict)))[0]

    @staticmethod
    def entry_file(json_dict: dict) -> str:
        """ Return the file of the entry of a page. vygoj.json is written by hand, so a value that
        is not a text is ignored """
        file = json_dict.get('file', '')
        return file if isinstance(file, str) else ''

    def calculate_total_points(self) -> float:
        """ Return the points of the page for each student: the ones of its banks of questions """
        return sum(bank.calculate_total_points() for bank in self.banks)

    def find_question(self, name: str) -> tuple:
        """ Return the bank (vyg.QuestionBank) and the question (vyg.Question) of the given name
        of the page, or (None, None) if it has none """
        for bank in self.banks:
            for question in bank.questions:
                if question.name == name:
                    return bank, question
        return None, None
