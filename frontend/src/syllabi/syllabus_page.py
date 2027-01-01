""" The printable letter to the students of a section (carta al estudiante): the outline of its
course, what its unit decided in the offer, who teaches it, and what its professors wrote, with its
assessment and its schedule. Nothing is copied: the page always has the current data. See "Letters
to the students" in design/readme.adoc """
import dataclasses

from flask_babel import gettext
from markupsafe import Markup

from content.rich_text import rich_html
from courses.course_controller import CourseController
from courses.course_section import CourseSection
from courses.offered_section import VIRTUALITIES
from courses.section_assistant import SectionAssistant
from courses.section_average import student_components
from courses.section_breakdown import section_scheme
from courses.section_grade import component_weights
from courses.section_team import SectionTeam
from courses.task_dates import TaskDates
from degrees.plan_course import PlanCourse
from outlines.course_outline import term_day
from outlines.linked_map import linked_outline_map, plan_items_of
from outlines.outline_page import OutlineText
from syllabi.syllabus_form import outline_of
from syllabi.syllabus_schedule import content_entries, section_weeks, task_entries
from users import User

@dataclasses.dataclass
class Contact:
    """ A person of the letter """
    # What they do in the section or in its course, in the language of the user
    role: str
    user: User
    # Whether the reader of the letter sees their email
    shows_email: bool = True
    # When and where a professor receives the students, or empty
    office_hours: str = ''
    office_place: str = ''

@dataclasses.dataclass
class AssessedPart:
    """ A component of the assessment scheme of the section, or of the nested scheme that breaks
    down another one """
    # Its number, e.g. 3.1, and its level, from 1
    number: str
    level: int
    component: object
    # Its percentage of the grade of the course
    weight: float

class Syllabus:
    """ The letter to the students of a section """

    def __init__(self, section: CourseSection, sees_all: bool):
        """ The letter of the section. sees_all tells whether the reader belongs to it
        (SyllabusReader.belongs()), so they see every email """
        self.section, self.sees_all = section, sees_all
        self.team = SectionTeam(section)
        self.date = term_day(section.year, section.term)
        # The version of its course, empty without a repo, or None if it cannot be read
        self.course = CourseController.section_course(section)
        self.item = self.plan_item()
        outline = outline_of(section)
        # The content of the outline (OutlineText), or None if none rules the section
        self.text = outline and OutlineText(outline.content,
            linked_outline_map(outline, self.date))

    def plan_item(self) -> PlanCourse | None:
        """ Return the place of the course in the study plan of the offer of the section, or in the
        one in force if that plan does not have it anymore, or None """
        items = plan_items_of([self.section.offered_course_id],
            self.date)[self.section.offered_course_id]
        return next((item for item in items if item.plan_id == self.section.offer.plan_id),
            items[0] if items else None)

    @property
    def methodology(self) -> Markup:
        """ The paragraphs of the methodology, or an empty text """
        syllabus = self.section.syllabus
        return Markup(rich_html(syllabus.methodology)) if syllabus else Markup()

    @property
    def has_own_references(self) -> bool:
        """ Whether its professors changed the references of the outline """
        return (self.section.syllabus is not None
            and self.section.syllabus.own_references is not None)

    @property
    def references(self) -> list:
        """ The bibliographic references of the section, or else the ones of the outline """
        if self.has_own_references:
            return [Markup(rich_html(text, True))
                for text in self.section.syllabus.own_references]
        return self.text.references if self.text else []

    def facts(self) -> list:
        """ Return what the unit decided of the section, the facts that it has, [(name, value)] """
        section = self.section
        dates = ' – '.join(date.isoformat() for date in (section.start_date, section.end_date)
            if date)
        if dates and not section.end_date:
            dates = gettext('From %(date)s', date=dates)
        return [(name, value) for name, value in (
            (gettext('Section'), section.padded_number()),
            (gettext('Term'), section.period()),
            (gettext('Dates'), dates),
            (gettext('Schedule'), section.schedule()),
            (gettext('Room'), section.room),
            (gettext('Virtuality'), str(VIRTUALITIES.get(section.virtuality, ''))),
        ) if value]

    def contacts(self) -> list:
        """ Return the people of the letter, Contact[]: the professors, the assistants, and who
        coordinates the course, its emphases, or the common courses of its study plan """
        found = [Contact(gettext('Professor'), link.user, office_hours=link.office_schedule(),
            office_place=link.office_place) for link in self.section.professor_links]
        found += [Contact(gettext('Assistant'), assistant.user, self.sees_all)
            for assistant in SectionAssistant.of_section(self.section.id)]
        if self.team.coordinator:
            found.append(Contact(gettext('Coordinator of the course'), self.team.coordinator))
        return found + self.plan_coordinators()

    def plan_coordinators(self) -> list:
        """ Return who coordinates the emphases that have the course, or the common courses of its
        plan if all of them have it, Contact[] """
        if self.item is None:
            return []
        if self.item.emphases:
            return [Contact(gettext('Coordinator of the emphasis %(name)s', name=emphasis.name),
                emphasis.coordinator) for emphasis in self.item.emphases if emphasis.coordinator]
        plan = self.item.plan
        return [Contact(gettext('Coordinator of the common courses'), plan.coordinator)] \
            if plan.emphases and plan.coordinator else []

    def assessment(self) -> list:
        """ Return the components of the grade, AssessedPart[], the ones of a breakdown after the
        component that it breaks down, without the ones that weigh nothing in this section, e.g. the
        concepts of a course without them """
        scheme = section_scheme(self.section)
        # The grade of who did nothing, whose components are the ones that the course has, or all of
        # them if its version cannot be read
        nothing = student_components(self.section, self.course, [])[-1][0] if self.course \
            else dict.fromkeys((component.key() for component in scheme.components), 0)
        weights = component_weights(nothing, scheme.component_weights())
        parts = []
        def add(components: list, level: int, prefix: str):
            """ Add the components, [(component, weight)] """
            for number, (component, weight) in enumerate(components, 1):
                parts.append(AssessedPart(f'{prefix}{number}', level, component, weight))
                if component.breakdown:
                    add([(nested, weight * nested.weight / 100)
                        for nested in component.breakdown.components], level + 1,
                        f'{prefix}{number}.')
        add([(component, weights[component.key()]) for component in scheme.components
            if component.key() in weights], 1, '')
        return parts

    def weeks(self) -> list:
        """ Return the schedule of the section, ScheduleWeek[] """
        starts, ends = content_entries(self.section, self.course)
        return section_weeks(self.section, starts, ends + task_entries(self.section))

    def lacks(self) -> list:
        """ Return what the letter lacks, for who writes it """
        professors, dates = self.section.professor_links, TaskDates.of_section(self.section.id)
        dated = { component_id for component_id, _ in dates }
        undated = [component.name for component in section_scheme(self.section).task_components()
            if component.task_count and component.id not in dated]
        return [text for text, is_lacking in (
            (gettext('The course has no published outline for the term of the section: ask who'
                ' manages its academic unit to publish it.'), self.text is None),
            (gettext('The methodology is not written yet.'), not self.methodology),
            (gettext('There are no bibliographic references.'), not self.references),
            (gettext('These professors have not written their office hours in Settings:'
                ' %(names)s.', names=', '.join(link.user.fullname or link.user.username
                for link in professors if not link.office_hours)),
                not all(link.office_hours for link in professors)),
            (gettext('The academic unit has not told the schedule of the lessons.'),
                not self.section.lessons and self.section.virtuality != 'virtual'),
            (gettext('The assessment weighs nothing yet.'), not self.assessment()),
            (gettext('Neither the contents nor the assessments have dates, so there is no'
                ' schedule.'), not self.weeks()),
            (gettext('The tasks of these components have no dates, which the professors of the'
                ' section write in its Others tab: %(names)s.', names=', '.join(undated)), undated),
        ) if is_lacking]
