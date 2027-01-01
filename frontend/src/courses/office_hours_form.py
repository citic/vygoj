""" The form of the office hours of a professor in a section (courses/office_hours.py), in the
Settings tab of its page """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from courses.offered_section import MAX_ROOM_LENGTH, SectionProfessor
from courses.section_schedule import MAX_SCHEDULE_LENGTH, ScheduleError, parse_schedule
from forms import clean_line

class OfficeHoursForm(flask_wtf.FlaskForm):
    """ The office hours of a professor in a section """
    office_hours = wtforms.StringField(lazy_gettext('Days and times'), filters=[clean_line],
        validators=[validators.Length(max=MAX_SCHEDULE_LENGTH)])
    office_place = wtforms.StringField(lazy_gettext('Place'), filters=[clean_line],
        validators=[validators.Length(max=MAX_ROOM_LENGTH)])
    # The hours of the text (parse_schedule())
    times = ()

    @staticmethod
    def of_professor(link: SectionProfessor) -> 'OfficeHoursForm':
        """ Return the form with the stored hours of the professor of a section """
        return OfficeHoursForm(formdata=None, office_hours=link.office_schedule(),
            office_place=link.office_place)

    def validate_office_hours(self, field: wtforms.StringField):
        """ Read the hours of the text, or tell how to write them """
        if len(field.data) > MAX_SCHEDULE_LENGTH:
            return
        try:
            self.times = parse_schedule(field.data)
        except ScheduleError as error:
            raise validators.ValidationError(gettext('Write the days and times of your office'
                ' hours, e.g. Mon 9:00-11:00, Thu 14:00-15:00, without hours at once.')) from error
