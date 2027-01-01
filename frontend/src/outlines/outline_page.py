""" The printable page of the outline of a course, its official program: its data in the study plan,
and the sections of its content (outlines/outline_content.py), in the language of the user. The
letter to the students of a section has the same sections (syllabi/syllabus_page.py). See "Course
outlines" in design/readme.adoc """
import dataclasses

from flask_babel import get_locale
from markupsafe import Markup

from content.rich_text import rich_html
from courses.concept_map import ConceptMap, load_concept_map, localized
from db import db
from degrees.degree import Degree, StudyPlan
from degrees.plan_course import PlanCourse
from outlines.outline_content import HOUR_KINDS, topic_objectives

@dataclasses.dataclass
class ContentRow:
    """ A row of the table of contents, a topic of the concept map of the course """
    # Its number, e.g. 2.1, and its level, from 1
    number: str
    level: int
    name: str
    # The numbers of the specific objectives that it contributes to, empty if they are the ones of
    # the topic that contains it, which the table shows
    objectives: list
    # The names of its concepts
    concepts: list

class OutlineText:
    """ The content of an outline in the language of the user, or else in its main one """

    def __init__(self, content: dict, concept_map: ConceptMap | None = None):
        """ concept_map is the one of the content, if it is already read and linked """
        self.content = content
        if concept_map is None:
            concept_map = load_concept_map(content.get('concept_map'), content['locales'])
            # It finds the names of the concepts
            concept_map.link()
        self.map = concept_map
        self.language = str(get_locale())

    @property
    def lang(self) -> str:
        """ The language of the texts, if it is not the one of the page, or an empty text """
        locales = self.content['locales']
        return '' if not locales or self.language in locales else locales[0]

    def text(self, field: str) -> str:
        """ Return the text of the field, empty without it """
        return self.localized(self.content.get(field) or '')

    def localized(self, text: str | dict) -> str:
        """ Return a text of the content in the language of the user """
        return localized(text, self.language, self.map.fallback) if text else ''

    def html(self, field: str) -> Markup:
        """ Return the paragraphs of the field """
        return Markup(rich_html(self.text(field)))

    def inline(self, text: str | dict) -> Markup:
        """ Return the HTML of a text of the content inside a paragraph """
        return Markup(rich_html(self.localized(text), True))

    @property
    def objectives(self) -> list:
        """ The specific objectives, in their order """
        return [self.inline(text) for text in (self.content.get('objectives') or {}).values()]

    @property
    def references(self) -> list:
        """ The bibliographic references, in their order """
        return [self.inline(text) for text in self.content.get('references') or []]

    @property
    def hours(self) -> list:
        """ The class hours per week of each kind that the course has, [(hours, name)] """
        hours = self.content.get('hours') or {}
        return [(hours[kind], str(name)) for kind, name in HOUR_KINDS.items() if hours.get(kind)]

    @property
    def total_hours(self) -> int | float:
        """ The class hours per week of all the kinds """
        return sum(hours for hours, _ in self.hours)

    def rows(self) -> list:
        """ Return the rows of the table of contents, ContentRow[]: the topics in the order of the
        tree, with the numbers of their places in it """
        numbers = { code: number for number, code in enumerate(self.content.get('objectives')
            or {}, 1) }
        rows, places, shown = [], [], []
        for topic, codes in topic_objectives(self.map):
            # The places of the topics that contain it, and its own one
            places = places[:topic.level]
            places += [0] * (topic.level - len(places))
            places[-1] += 1
            objectives = sorted({ numbers[code] for code in codes if code in numbers })
            # The objectives of the topic that contains it, which does not repeat them
            shown = shown[:topic.level - 1]
            repeated = bool(shown) and shown[-1] == objectives
            shown.append(objectives)
            rows.append(ContentRow('.'.join(map(str, places)) + ('.' if len(places) == 1 else ''),
                topic.level, self.map.text(topic.name, self.language),
                [] if repeated else objectives,
                [self.map.name(code, self.language) for code in self.concept_codes(topic)]))
        return rows

    @staticmethod
    def concept_codes(topic) -> list:
        """ Return the codes of the concepts of the topic, the ones that it reassesses first,
        whether its map is linked or not """
        return list(dict.fromkeys([*topic.reassess, *topic.concepts]))

def plan_items_of(course_id: int) -> list:
    """ Return the places of the course in the study plans (PlanCourse), first the ones in force,
    the ones of careers, and the last ones """
    items = db.session.scalars(db.select(PlanCourse).join(StudyPlan).join(Degree)
        .where(PlanCourse.course_id == course_id)).all()
    return sorted(items, key=lambda item: (item.plan.has_started(), item.plan.is_career,
        item.plan.start_date() is not None and item.plan.start_date().toordinal(), -item.id),
        reverse=True)
