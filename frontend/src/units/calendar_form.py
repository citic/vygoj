""" The form of the calendar of an institution (units/institution_calendar.py) in its page: whether
it keeps Holy Week, and a table with a row per break. The rows without any value are ignored, so
the form works without scripts: its last row is always empty """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from courses.course_section import MAX_YEAR, MIN_YEAR
from forms import strip
from units.institution_calendar import (MAX_BREAK_DAYS, MAX_BREAK_NAME_LENGTH, MAX_BREAKS,
    InstitutionCalendar, LessonBreak)

class BreakForm(wtforms.Form):
    """ A row of the table of breaks """
    name = wtforms.StringField(lazy_gettext('Name'), filters=[strip],
        validators=[validators.Length(max=MAX_BREAK_NAME_LENGTH)])
    first_day = wtforms.DateField(lazy_gettext('First day'), validators=[validators.Optional()])
    last_day = wtforms.DateField(lazy_gettext('Last day'), validators=[validators.Optional()])
    yearly = wtforms.BooleanField(lazy_gettext('Every year'))

    def is_empty(self) -> bool:
        """ Return whether nobody wrote a name nor a date in the row, valid or not """
        return not self.name.data and not any(''.join(field.raw_data or ()).strip()
            for field in (self.first_day, self.last_day))

    def validate(self, extra_validators=None) -> bool:
        """ Check the fields of a row that is not empty, and that its days are in order, few, and in
        the years of the sections. A break without last day has one day """
        if self.is_empty():
            return True
        super().validate(extra_validators)
        first, last = self.first_day.data, self.last_day.data
        if not self.name.data:
            self.name.errors = [gettext('Write a name.')]
        for field in (self.first_day, self.last_day):
            if field.data and not MIN_YEAR <= field.data.year <= MAX_YEAR:
                field.errors = [gettext('Write a year from %(first)s to %(last)s.',
                    first=MIN_YEAR, last=MAX_YEAR)]
        if not first and not self.first_day.errors:
            self.first_day.errors = [gettext('Write a date.')]
        if first and last and last < first:
            self.last_day.errors = [gettext('The last day must not be before the first one.')]
        elif first and last and (last - first).days >= MAX_BREAK_DAYS:
            self.last_day.errors = [gettext('A break has at most %(count)d days.',
                count=MAX_BREAK_DAYS)]
        return not self.errors

    def lesson_break(self) -> LessonBreak:
        """ Return the break of the valid row, not stored """
        return LessonBreak(name=self.name.data, first_day=self.first_day.data,
            last_day=self.last_day.data or self.first_day.data, yearly=self.yearly.data)

class CalendarForm(flask_wtf.FlaskForm):
    """ The calendar of an institution that administrators fill """
    skips_holy_week = wtforms.BooleanField(lazy_gettext('No lessons in Holy Week'))
    # At least a row, which institution-calendar.js copies to add others, and one more than the most
    # breaks, so too many of them are an error
    breaks = wtforms.FieldList(wtforms.FormField(BreakForm), min_entries=1,
        max_entries=MAX_BREAKS + 1)

    @staticmethod
    def of_calendar(calendar: InstitutionCalendar) -> 'CalendarForm':
        """ Return the form with the breaks of the calendar, and an empty row to add one """
        fields = ('name', 'first_day', 'last_day', 'yearly')
        return CalendarForm(formdata=None, data={ 'skips_holy_week': calendar.skips_holy_week,
            'breaks': [*({ name: getattr(item, name) for name in fields }
                for item in calendar.breaks), { 'name': '' }] })

    def rows(self) -> list:
        """ Return the rows of the form that are not empty (BreakForm) """
        return [entry.form for entry in self.breaks if not entry.form.is_empty()]

    def calendar(self) -> InstitutionCalendar:
        """ Return the calendar of the valid form, not stored """
        return InstitutionCalendar(self.skips_holy_week.data,
            [row.lesson_break() for row in self.rows()])

    def validate(self, extra_validators=None) -> bool:
        """ Check the rows, and that they are not too many """
        valid = super().validate(extra_validators)
        if len(self.rows()) > MAX_BREAKS:
            self.breaks.errors = [*self.breaks.errors, gettext(
                'An institution has at most %(count)d breaks.', count=MAX_BREAKS)]
            return False
        return valid
