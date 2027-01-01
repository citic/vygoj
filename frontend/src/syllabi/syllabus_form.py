""" The form of the texts of the letter to the students of a section, in the Letter tab of its page
(templates/section_syllabus.html). Until somebody saves it, it starts with the texts of the last
letter that the user wrote for the course, and with the references of its outline """
import flask_wtf
import wtforms
from flask_babel import get_locale, gettext, lazy_gettext
from wtforms import validators

from courses.concept_map import localized
from courses.course_section import CourseSection
from courses.section_team import SectionTeam
from db import db
from forms import clean_line, clean_text
from outlines.course_outline import CourseOutline, term_day
from outlines.outline_content import MAX_REFERENCE_LENGTH, MAX_REFERENCES
from syllabi.section_syllabus import SectionSyllabus

MAX_METHODOLOGY_LENGTH = 20_000

class SyllabusForm(flask_wtf.FlaskForm):
    """ The methodology and the references of a section, or of all the ones of its team. Its page
    has other forms, so its fields have ids of their own """
    methodology = wtforms.TextAreaField(lazy_gettext('Methodology'), id='syllabus_methodology',
        filters=[clean_text], validators=[validators.Length(max=MAX_METHODOLOGY_LENGTH)])
    references = wtforms.TextAreaField(lazy_gettext('References'), id='syllabus_references',
        filters=[clean_text],
        validators=[validators.Length(max=MAX_REFERENCES * MAX_REFERENCE_LENGTH)])
    # The section whose letter the form starts with (CourseSection), or None for the stored one
    source = None
    # The references of the outline of the course, in the language of the user
    outline_references = ()

    @staticmethod
    def of_team(team: SectionTeam, sent: bool = False) -> 'SyllabusForm':
        """ Return the form of the section of the team, with what the user sent, or else the stored
        texts, or the suggested ones for who may save them """
        section, official = team.section, outline_references(team.section)
        stored, source = section.syllabus, None
        if stored is None and team.may_configure:
            stored = suggested_syllabus(section, team.user_id)
            source = stored and stored.section
        references = stored.own_references if stored else None
        values = { 'methodology': stored.methodology if stored else '',
            'references': '\n'.join(official if references is None else references) }
        form = SyllabusForm(**values) if sent else SyllabusForm(formdata=None, **values)
        form.source, form.outline_references = source, official
        return form

    def texts(self) -> tuple:
        """ Return the texts of the letter (SectionSyllabus.texts()). The references that are the
        ones of the outline are not stored, so the letter follows its changes """
        references = reference_lines(self.references.data)
        return (self.methodology.data,
            None if references == list(self.outline_references) else references)

    def validate_references(self, field: wtforms.TextAreaField):
        """ Check how many references the text has, and their lengths """
        references = reference_lines(field.data)
        if len(references) > MAX_REFERENCES:
            raise validators.ValidationError(gettext('Write up to %(count)d references, one in each'
                ' line.', count=MAX_REFERENCES))
        longest = max(references, key=len, default='')
        if len(longest) > MAX_REFERENCE_LENGTH:
            raise validators.ValidationError(gettext('A reference has up to %(count)d characters:'
                ' %(start)s…', count=MAX_REFERENCE_LENGTH, start=longest[:60]))

def reference_lines(text: str) -> list:
    """ Return the references of the text of the form, one in each line """
    return [line for line in map(clean_line, text.split('\n')) if line]

def outline_of(section: CourseSection) -> CourseOutline | None:
    """ Return the outline that rules the section, the one in force in its term, or None """
    return CourseOutline.in_force([section.offered_course_id],
        term_day(section.year, section.term)).get(section.offered_course_id)

def outline_references(section: CourseSection) -> list:
    """ Return the texts of the references of the outline of the section, in the language of the
    user, or else in its main one, each one in a line """
    outline = outline_of(section)
    content = outline.content if outline else {}
    fallback = (content.get('locales') or [None])[0]
    return [clean_line(localized(text, str(get_locale()), fallback))
        for text in content.get('references') or []]

def suggested_syllabus(section: CourseSection, user_id: int) -> SectionSyllabus | None:
    """ Return the letter that the one of the section starts with: the last one that the user saved
    in another section of the same course of the institution, or None """
    return db.session.scalar(db.select(SectionSyllabus).join(CourseSection)
        .where(CourseSection.offered_course_id == section.offered_course_id,
            CourseSection.id != section.id, SectionSyllabus.author_id == user_id)
        .order_by(SectionSyllabus.saved_at.desc(), SectionSyllabus.section_id.desc()).limit(1))
