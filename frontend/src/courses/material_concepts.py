""" The concepts that the problems and pages of a course cite (#207), as its pages show them: the
Concepts column of the contents of the course (templates/course.html), whose links filter the
contents by a concept (static/js/course/contents-table.js), and the information panel of a problem
(templates/problem_info.html), whose links open the course filtered by it. Both show them with
cited_concepts() of templates/macros.html. Concepts are the codes that the entries and files of the
materials cite, which material_points.py reads with their points; the concept map of the course
(courses/concept_map.py) gives their names and synonyms in the language of the user """
import re

import vyg
from content.material_warnings import warning_text

# Field of the search of the contents of a course that looks only in the concepts, e.g.
# concept:loop, as the fields of the searches of the page of a section
CONCEPT_FIELD = 'concept'

def concept_query(code: str) -> str:
    """ Return the search of the contents of a course that keeps the materials that cite the
    concept of the given code, e.g. concept:loop, or concept:"nested loops" for a code with spaces,
    which only a course without a map takes. Quotes limit the text, so the code loses its own """
    text = code.replace('"', '')
    return f'{CONCEPT_FIELD}:"{text}"' if re.search(r'\s', text) else f'{CONCEPT_FIELD}:{text}'

def concept_view(course: vyg.Course, code: str, language: str) -> dict:
    """ Return a concept that a material of the course cites, for the pages: its code, its name in
    the given language, or its code if the map of the course does not have it, its synonyms, which
    the search of the contents finds too, and the search that finds its materials """
    concept_map = course.concept_map
    return { 'code': code, 'query': concept_query(code),
        'name': concept_map.name(code, language) if concept_map else code,
        'synonyms': concept_map.synonyms(code, language) if concept_map else [] }

def contents_concepts(course: vyg.Course, cited: dict, language: str, checked: bool) -> dict:
    """ Return the concepts of the problems and pages of the course for the Concepts column of its
    contents, only the materials that cite some, as {name: {'concepts': [...], 'warnings':
    [...]}}: their concepts (concept_view()) from the codes that they cite ({name: codes}). For the
    professor of the course (checked), the ones that its map lacks have 'lacking', and the warnings
    are the texts that tell how to fix them, the same as the pages of the materials """
    concept_map = course.concept_map
    views, texts = {}, {}
    for code in dict.fromkeys(code for codes in cited.values() for code in codes):
        views[code] = concept_view(course, code, language)
        if checked and concept_map and concept_map.lacks(code):
            views[code]['lacking'] = True
            texts[code] = warning_text(*concept_map.lack_warning(code))
    return { name: { 'concepts': [views[code] for code in codes],
            'warnings': [texts[code] for code in codes if code in texts] }
        for name, codes in cited.items() if codes }

def material_concepts(material: vyg.Material, language: str, checked: bool) -> dict | None:
    """ Return the concepts of a loaded problem or page, and the warnings of the ones that the map
    of its course lacks if they are checked, as contents_concepts(), or None if it cites none """
    return contents_concepts(material.get_course(), { material.name: material.concepts },
        language, checked).get(material.name)
