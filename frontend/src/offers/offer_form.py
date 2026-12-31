""" The form of the offer of a study plan in a term (offers/plan_offer.py), which the page of an
academic unit shows over its table of offers (static/js/floating-form.js) """
import flask_wtf
import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from courses.course_section import (DURATIONS, INDEFINITE, MAX_WEEKS, MAX_YEAR, MIN_WEEKS,
    MIN_YEAR, NO_YEAR, TERMS, CourseSection)
from db import db
from forms import choices
from offers.plan_offer import OFFER_DURATIONS, PlanOffer

def year_field(field_id: str, validator) -> wtforms.IntegerField:
    """ Return the field of the year of an offer, required or optional """
    return wtforms.IntegerField(lazy_gettext('Year'), id=field_id,
        validators=[validator, validators.NumberRange(MIN_YEAR, MAX_YEAR)])

def start_field(field_id: str) -> wtforms.DateField:
    """ Return the field of the first day of the lessons """
    return wtforms.DateField(lazy_gettext('Start date'), id=field_id,
        validators=[validators.Optional()])

def weeks_field(field_id: str) -> wtforms.IntegerField:
    """ Return the field of the weeks of the lessons """
    return wtforms.IntegerField(lazy_gettext('Weeks'), id=field_id,
        validators=[validators.Optional(), validators.NumberRange(MIN_WEEKS, MAX_WEEKS)])

class OfferForm(flask_wtf.FlaskForm):
    """ The data of an offer. Its ids are not the ones of the other forms of the page """
    year = year_field('offer_year', validators.InputRequired())
    term = wtforms.SelectField(lazy_gettext('Term'), id='offer_term',
        choices=choices((term, term) for term in TERMS))
    start_date = start_field('offer_start_date')
    duration = wtforms.SelectField(lazy_gettext('Duration'), id='offer_duration',
        default='semester', choices=choices(OFFER_DURATIONS.items()))
    weeks = weeks_field('offer_weeks')

    def check(self, offer: PlanOffer):
        """ Add an error to the form if the plan has another offer in the term, if the offer changes
        its term and has sections, whose numbers may be of others there, or if the start date is in
        another year, which is a typing error. The first term of a year may start at the end of the
        previous one, and the third one at the beginning of the next one """
        year, term = self.year.data or NO_YEAR, self.term.data
        same_term = db.select(PlanOffer.id).where(PlanOffer.plan_id == offer.plan_id,
            PlanOffer.year == year, PlanOffer.term == term)
        has_sections = False
        if offer.id is not None:
            same_term = same_term.where(PlanOffer.id != offer.id)
            has_sections = db.session.scalar(db.select(CourseSection.id)
                .where(CourseSection.offer_id == offer.id).limit(1)) is not None
        if db.session.scalar(same_term.limit(1)) is not None:
            self.term.errors.append(gettext('The plan has another offer in this term.') if term
                else gettext('The plan has another offer of this year.') if year
                else gettext('The plan has a permanent offer already.'))
        elif has_sections and (year, term) != (offer.year, offer.term):
            self.term.errors.append(gettext('The offer has sections, so its year and term do not'
                ' change.'))
        start_date = self.start_date.data
        if start_date and year and not year - 1 <= start_date.year <= year + (term == TERMS[-1]):
            self.start_date.errors.append(gettext('Write a date of the year of the offer.'))

    def store_in(self, offer: PlanOffer):
        """ Copy the valid fields to the offer """
        self.populate_obj(offer)
        offer.year = offer.year or NO_YEAR
        if offer.duration == INDEFINITE:
            offer.weeks = None

class FreeOfferForm(OfferForm):
    """ The data of an offer of complementary or free courses (#253): of a term, of a year, or
    permanent, without both, and of any duration """
    year = year_field('free_offer_year', validators.Optional())
    term = wtforms.SelectField(lazy_gettext('Term'), id='free_offer_term',
        choices=choices([('', lazy_gettext('No term')), *((term, term) for term in TERMS)]))
    start_date = start_field('free_offer_start_date')
    duration = wtforms.SelectField(lazy_gettext('Duration'), id='free_offer_duration',
        default='semester', choices=choices(DURATIONS.items()))
    weeks = weeks_field('free_offer_weeks')

    def check(self, offer: PlanOffer):
        """ Add an error to the form also if it has a term without its year, or if the lessons of a
        permanent offer start in another century, which is a typing error """
        start_date = self.start_date.data
        if self.term.data and self.year.data is None:
            self.year.errors.append(gettext('Write the year of the term.'))
        elif start_date and not MIN_YEAR <= start_date.year <= MAX_YEAR:
            self.start_date.errors.append(gettext('Write a year from %(first)s to %(last)s.',
                first=MIN_YEAR, last=MAX_YEAR))
        else:
            super().check(offer)

def form_of(offer: PlanOffer) -> OfferForm:
    """ Return the form of the offer, with the data of the request """
    return FreeOfferForm() if offer.is_extracurricular else OfferForm()
