""" Pages of a course """
import posixpath

from vyg.material import Material
from vyg.resource import Resource


class Page(Resource, material_type='page'):
    """ A page is a material written in a file of the course repo, in AsciiDoc, Markdown, or HTML:
    text, images, and videos, e.g. a lesson. The contents of the course list it among the problems.
    After its description, other materials can be nested """
    def __init__(self, json_dict: dict, parent: Material):
        """ Construct this object getting values from the given dictionary """
        super().__init__(json_dict, parent)
        # The file of the page, relative to the folder of its parent, e.g.
        # '_lessons/file_concept.adoc'. The folder of the file is the folder of the page: the
        # files that it includes and its images and videos are relative to it, so several pages
        # may share a folder
        self.file = Page.entry_file(json_dict)
        # The content of the page in HTML, which the frontend converts from its file when it loads
        # the page
        self.content = ''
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
