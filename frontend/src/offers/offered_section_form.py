""" The form of a section that an academic unit offers (courses/offered_section.py), which the page
of the unit shows over the courses of the offer (static/js/floating-form.js) """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from courses.course_section import MAX_NUMBER, MIN_NUMBER, CourseSection, taken_numbers
from courses.offered_section import MAX_ROOM_LENGTH, MAX_SECTION_PROFESSORS, VIRTUALITIES
from courses.section_schedule import MAX_SCHEDULE_LENGTH, ScheduleError, parse_schedule
from courses.section_roster import has_student_work
from db import db
from forms import IdsField, choices, clean_line
from offers.professor_search import active_professors

class OfferedSectionForm(flask_wtf.FlaskForm):
    """ What the unit decides of a section. Its ids are not the ones of the other forms of the
    page """
    # The level of virtuality of a section that tells none
    DEFAULT_VIRTUALITY = 'in_person'
    # Written with 3 digits, e.g. 001, which a number field would drop
    number = wtforms.IntegerField(lazy_gettext('Section number'), id='offered_number',
        widget=wtforms.widgets.TextInput(), render_kw={ 'inputmode': 'numeric', 'maxlength': 3 },
        validators=[validators.InputRequired(), validators.NumberRange(MIN_NUMBER, MAX_NUMBER)])
    virtuality = wtforms.SelectField(lazy_gettext('Level of virtuality'), id='offered_virtuality',
        default=DEFAULT_VIRTUALITY, choices=choices(VIRTUALITIES.items()))
    professor_ids = IdsField(lazy_gettext('Professors'), id='offered_professors')
    schedule = wtforms.StringField(lazy_gettext('Schedule'), id='offered_schedule',
        filters=[clean_line], validators=[validators.Length(max=MAX_SCHEDULE_LENGTH)])
    room = wtforms.StringField(lazy_gettext('Room'), id='offered_room', filters=[clean_line],
        validators=[validators.Length(max=MAX_ROOM_LENGTH)])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The lessons of the schedule, [(day, start, end)]
        self.lesson_times = []

    def validate_schedule(self, field: wtforms.StringField):
        """ Read the lessons of the schedule, unless it is too long """
        if len(field.data) > MAX_SCHEDULE_LENGTH:
            return
        try:
            self.lesson_times = parse_schedule(field.data)
        except ScheduleError as error:
            raise validators.ValidationError(gettext('Write the days and times of the lessons, e.g.'
                ' Mon 9:00-12:00, Thu 10:00-12:00, without lessons at once.')) from error

    def removed_professors(self, section: CourseSection) -> list:
        """ Return the professors (User) of the section that the form does not have, who lose their
        access to it and its students, or an empty list if nobody configured it """
        if not section.configured:
            return []
        return [professor for professor in section.professors
            if professor.id not in self.professor_ids.data]

    def check(self, section: CourseSection):
        """ Add an error to the form if another section of the course has the number in the term,
        also one that a professor offers out of the units, if the section has students, whose
        solutions its number names, or if its professors are not users with that role. The ones that
        the section has may stay """
        same_number = db.select(CourseSection.id).where(
            CourseSection.offered_course_id == section.offered_course_id,
            CourseSection.year == section.year, CourseSection.term == section.term,
            CourseSection.campus_code == section.campus_code,
            CourseSection.number == self.number.data)
        if section.id is not None:
            same_number = same_number.where(CourseSection.id != section.id)
        if db.session.scalar(same_number.limit(1)) is not None:
            self.number.errors.append(gettext('The course has another section with this number.'))
        elif section.id is None or self.number.data != section.number:
            if section.id is not None and has_student_work(section):
                self.number.errors.append(gettext('The section has or had students, so its number'
                    ' does not change.'))
            elif taken_numbers(section.course_name, section, [self.number.data]):
                self.number.errors.append(gettext('The course %(name)s has another section with'
                    ' this number.', name=section.course_name))
        # A tuple while it has no errors
        self.professor_ids.errors = self.professor_errors(section.professor_ids)

    def professor_errors(self, current_ids: list) -> list:
        """ Return the errors of the professors, given the ids of the current ones """
        user_ids = self.professor_ids.data
        if len(user_ids) > MAX_SECTION_PROFESSORS:
            return [gettext('A section has at most %(max)d professors.',
                max=MAX_SECTION_PROFESSORS)]
        new_ids = set(user_ids) - set(current_ids)
        if len(set(user_ids)) != len(user_ids) or active_professors(new_ids) != new_ids:
            return [gettext('A professor is repeated, or no longer is one. Choose them again.')]
        return []

def form_values(section: CourseSection) -> dict:
    """ Return the fields of the form of the section for its script, but the professors, which the
    script shows by their names (offers/professor_search.py). Nobody told the level of virtuality of
    a section that a professor made by themselves """
    return { 'number': section.padded_number(),
        'virtuality': section.virtuality or OfferedSectionForm.DEFAULT_VIRTUALITY,
        'schedule': section.schedule(), 'room': section.room }
