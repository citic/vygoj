""" The form of the offer of a study plan in a term (offers/plan_offer.py), which the page of an
academic unit shows over its table of offers (static/js/floating-form.js) """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from courses.course_section import (MAX_WEEKS, MAX_YEAR, MIN_WEEKS, MIN_YEAR, TERMS,
    CourseSection)
from db import db
from forms import choices
from offers.plan_offer import OFFER_DURATIONS, PlanOffer

class OfferForm(flask_wtf.FlaskForm):
    """ The data of an offer. Its ids are not the ones of the other forms of the page """
    year = wtforms.IntegerField(lazy_gettext('Year'), id='offer_year',
        validators=[validators.InputRequired(), validators.NumberRange(MIN_YEAR, MAX_YEAR)])
    term = wtforms.SelectField(lazy_gettext('Term'), id='offer_term',
        choices=choices((term, term) for term in TERMS))
    start_date = wtforms.DateField(lazy_gettext('Start date'), id='offer_start_date',
        validators=[validators.Optional()])
    duration = wtforms.SelectField(lazy_gettext('Duration'), id='offer_duration',
        default='semester', choices=choices(OFFER_DURATIONS.items()))
    weeks = wtforms.IntegerField(lazy_gettext('Weeks'), id='offer_weeks',
        validators=[validators.Optional(), validators.NumberRange(MIN_WEEKS, MAX_WEEKS)])

    def check(self, offer: PlanOffer):
        """ Add an error to the form if the plan has another offer in the term, if the offer changes
        its term and has sections, whose numbers may be of others there, or if the start date is in
        another year, which is a typing error. The first term of a year may start at the end of the
        previous one, and the third one at the beginning of the next one """
        same_term = db.select(PlanOffer.id).where(PlanOffer.plan_id == offer.plan_id,
            PlanOffer.year == self.year.data, PlanOffer.term == self.term.data)
        has_sections = False
        if offer.id is not None:
            same_term = same_term.where(PlanOffer.id != offer.id)
            has_sections = db.session.scalar(db.select(CourseSection.id)
                .where(CourseSection.offer_id == offer.id).limit(1)) is not None
        if db.session.scalar(same_term.limit(1)) is not None:
            self.term.errors.append(gettext('The plan has another offer in this term.'))
        elif has_sections and (self.year.data, self.term.data) != (offer.year, offer.term):
            self.term.errors.append(gettext('The offer has sections, so its year and term do not'
                ' change.'))
        start_date = self.start_date.data
        last_year = self.year.data + (self.term.data == TERMS[-1])
        if start_date and not self.year.data - 1 <= start_date.year <= last_year:
            self.start_date.errors.append(gettext('Write a date of the year of the offer.'))
