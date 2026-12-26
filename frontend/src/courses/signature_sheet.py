""" The signature sheets of a section: pages that its professor prints, where the students sign by
hand that they got the program of the course, came to an exam, or agree with a change. The form of
the Students tab (templates/section_students.html) opens them, with its fields in the URL, so
VygOJ stores nothing of them. See "Signature sheets" in design/readme.adoc """
import datetime

import flask_wtf
import wtforms
from flask_babel import format_date, format_time, gettext, lazy_gettext
from wtforms import validators

from courses.course_section import CourseSection
from forms import clean_line
from units.unit_logo import logo_src, logo_unit

# Most signatures that a professor asks for. A section with more students has all of them
MAX_SIGNATURES = 500
# Longest description of the activity, in characters
MAX_DESCRIPTION_LENGTH = 200
# Most logos of academic units, the ones that the header has room for (static/css/signatures.css)
MAX_UNIT_LOGOS = 6

class SignatureForm(flask_wtf.FlaskForm):
    """ What a signature sheet shows, sent in the URL (GET). Every field is optional: the sheet
    leaves out the empty ones """

    class Meta:
        """ The form changes nothing in the server, so it needs no CSRF token, which would be in
        the URL """
        csrf = False

    # The page of the section has other forms, so the ids tell the ones of this one
    date = wtforms.DateField(lazy_gettext('Date'), [validators.Optional()], id='signatures_date')
    start_time = wtforms.TimeField(lazy_gettext('Start time'), [validators.Optional()],
        id='signatures_start_time')
    end_time = wtforms.TimeField(lazy_gettext('End time'), [validators.Optional()],
        id='signatures_end_time')
    description = wtforms.StringField(lazy_gettext('Description of the activity'),
        [validators.Length(max=MAX_DESCRIPTION_LENGTH)], filters=[clean_line],
        id='signatures_description')
    count = wtforms.IntegerField(lazy_gettext('Number of signatures'),
        [validators.Optional(), validators.NumberRange(1, MAX_SIGNATURES)], id='signatures_count')
    uppercase = wtforms.BooleanField(lazy_gettext('Names in uppercase'), default=True,
        id='signatures_uppercase')
    generic = wtforms.BooleanField(lazy_gettext('Generic signature sheet'),
        id='signatures_generic')

    def validate_end_time(self, field):
        """ The activity ends after it starts """
        if self.start_time.data and field.data <= self.start_time.data:
            raise validators.ValidationError(gettext('The end time must be after the start time.'))

def least_count(students: list) -> int:
    """ Return the least number of signatures that the form takes for the given students, which is
    also the suggested one: a sheet never leaves out a student """
    return min(max(len(students), 1), MAX_SIGNATURES)

def signature_rows(students: list, form: SignatureForm) -> list:
    """ Return the rows of the sheet as (student code, name): the given students (RosterRow), all
    of them even if the form asks for less signatures, and then the empty ones, where others write
    their data. A generic sheet has only empty rows. The invited students without a name have their
    email, so the professor finds them """
    listed = [] if form.generic.data else [(student.student_code,
        (student.name.upper() if form.uppercase.data else student.name) or student.email)
        for student in students]
    count = form.count.data or least_count(students)
    return listed + [('', '')] * (count - len(listed))

def moment_text(date: datetime.date | None, start: datetime.time | None,
        end: datetime.time | None) -> str:
    """ Return the date and the hours of the activity in the language of the user, only the given
    ones, e.g. 'Friday, December 25, 2026, 8:00 AM – 9:50 AM' """
    first, last = (time and format_time(time, 'short', rebase=False) for time in (start, end))
    if first and last:
        hours = f'{first} – {last}'
    else:
        hours = first or (last and gettext('until %(time)s', time=last))
    return ', '.join(text for text in (date and format_date(date, 'full'), hours) if text)

def unit_logos(section: CourseSection) -> list:
    """ Return the academic units whose logos represent the ones that offer the section, the main
    one first, without repeating them, as many as the header has room for: each unit, or else the
    nearest one with a logo that contains it, but the institution, whose logo has its own place """
    represented = (logo_unit(link.unit) for link in section.unit_links)
    return list(dict.fromkeys(unit for unit in represented
        if unit and unit.parent_id is not None))[:MAX_UNIT_LOGOS]

def signature_header(section: CourseSection, form: SignatureForm) -> dict:
    """ Return the data of the header of the sheet, but the ones of the course: the institution
    and the main unit that offer the section, if any, with their logos, its professor, and the
    activity. A generic sheet is for students of several sections, so it has no section """
    professor = section.course.repo.user
    return {
        'institution': section.institution,
        'institution_logo': section.institution if logo_src(section.institution) else None,
        'unit': section.unit_links[0].unit if section.unit_links else None,
        'unit_logos': unit_logos(section),
        'number': None if form.generic.data else section.padded_number(),
        'professor': professor.fullname or professor.username,
        'moment': moment_text(form.date.data, form.start_time.data, form.end_time.data),
        'description': form.description.data,
    }
