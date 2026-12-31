""" The offers of courses of the academic units (#249): the sections that a unit opens in a term for
the students of one of its study plans, for the ones of its institution if they are complementary
courses (#260), or for anybody if they are free courses (#253). Who heads the unit makes the offer
little by little, so it is in preparation, and only the unit sees it, until they publish it.
See "Offers of courses" in design/readme.adoc """
import datetime

from flask_babel import gettext, lazy_gettext

from courses.course_section import (DURATIONS, INDEFINITE, MAX_WEEKS, MIN_WEEKS, NO_YEAR,
    TERMS)
from courses.repo_course import now
from courses.section_calendar import today
from courses.section_period import period_name
from db import db, is_id
from degrees.degree import TERM_MONTHS, Degree, StudyPlan
from units.academic_unit import AcademicUnit

# Most offers of a study plan, three terms a year for more years than a plan lasts
MAX_OFFERS = 100
# Most sections of an offer
MAX_OFFER_SECTIONS = 1000
# Durations of the sections of an offer of a degree, the ones of DURATIONS that last a term. The
# complementary and free courses may have any of them
OFFER_DURATIONS = { value: name for value, name in DURATIONS.items() if value != INDEFINITE }
# States of the offers, as {value: name}
OFFER_STATES = {
    'preparation': lazy_gettext('In preparation'),
    'published': lazy_gettext('Published'),
}

class PlanOffer(db.Model):
    """ The offer of a study plan in a term. The one of a plan of complementary or free courses
    (#253) may also be of a year, or permanent, without both """
    __tablename__ = 'plan_offers'
    __table_args__ = (
        db.UniqueConstraint('plan_id', 'year', 'term', name='plan_offers_term_key'),
        db.CheckConstraint(f'weeks BETWEEN {MIN_WEEKS} AND {MAX_WEEKS}',
            name='plan_offers_weeks_check'),
        db.CheckConstraint("year > 0 OR term = ''", name='plan_offers_year_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # A plan with offers is not deleted
    plan_id = db.Column(db.Integer, db.ForeignKey('study_plans.id'), nullable=False)
    # NO_YEAR for a permanent offer
    year = db.Column(db.Integer, nullable=False)
    # One of TERMS, or empty for the offer of a year and for a permanent one
    term = db.Column(db.String(3), nullable=False)
    # What the sections of the offer start with: the first day of their lessons, or None if it is
    # not known yet, a key of DURATIONS, and their weeks, or None for the ones that the form
    # of a section suggests
    start_date = db.Column(db.Date)
    duration = db.Column(db.String(16), nullable=False)
    weeks = db.Column(db.Integer)
    # When it was published, or None while it is in preparation
    published_at = db.Column(db.DateTime(timezone=True))
    plan = db.relationship(StudyPlan)

    @staticmethod
    def find(offer_id: int) -> 'PlanOffer | None':
        """ Return the offer of the given id, or None """
        return db.session.get(PlanOffer, offer_id) if is_id(offer_id) else None

    @property
    def unit(self) -> AcademicUnit:
        """ The unit that offers the degree of the plan, whose managers change the offer """
        return self.plan.unit

    @property
    def is_extracurricular(self) -> bool:
        """ Whether its courses are the complementary or free ones of the unit """
        return self.plan.is_extracurricular

    @property
    def kind(self) -> str:
        """ The kind of its sections (SectionAudience.kind) """
        return self.plan.kind

    def term_name(self) -> str:
        """ Return the year and term of the offer, as the ones of a section, e.g. 2027-I, or 2027
        for the one of a year, or that it is permanent """
        return period_name(self.year, self.term) or gettext('Permanent')

    def is_published(self) -> bool:
        """ Return whether everybody sees the offer """
        return self.published_at is not None

    def state(self) -> str:
        """ Return the state of the offer, a key of OFFER_STATES """
        return 'published' if self.is_published() else 'preparation'

    def publish(self, is_published: bool):
        """ Publish the offer, or take it back to its preparation """
        self.published_at = now() if is_published else None

    def section_dates(self) -> dict:
        """ Return what the sections of the offer start with. Their professors change it in the
        settings of each one """
        return { 'start_date': self.start_date, 'duration': self.duration, 'weeks': self.weeks }

    def values(self) -> dict:
        """ Return the fields of the offer for its form and the activity log """
        return { 'year': self.year, 'term': self.term,
            'start_date': self.start_date and self.start_date.isoformat(),
            'duration': self.duration, 'weeks': self.weeks }

    def form_values(self) -> dict:
        """ Return the fields of the offer for its form, without the year of a permanent one """
        return { **self.values(), 'year': self.year or None }

    def copy_values(self) -> dict:
        """ Return what the form of a copy of the offer suggests: the same term a year later, or the
        next term if it is permanent, since a plan has only one """
        term = { 'year': self.year + 1, 'term': self.term } if self.year else next_term()
        return { **term, 'duration': self.duration, 'weeks': self.weeks }

def offers_of(unit: AcademicUnit) -> dict:
    """ Return the offers of the study plans of the unit, the permanent one first, and then from the
    last term to the first one, as {plan id: [PlanOffer]}, without the plans that have none """
    offers = {}
    for offer in db.session.scalars(db.select(PlanOffer).join(StudyPlan).join(Degree)
            .where(Degree.unit_id == unit.id)
            .order_by((PlanOffer.year == NO_YEAR).desc(), PlanOffer.year.desc(),
                PlanOffer.term.desc())):
        offers.setdefault(offer.plan_id, []).append(offer)
    return offers

def first_values(plan: StudyPlan, offers: list) -> dict:
    """ Return what the form of a new offer of the plan suggests, given the ones that it has: the
    permanent one of the complementary and free courses, which students join at any time, or else
    the next term """
    if plan.is_extracurricular and all(offer.year for offer in offers):
        return { 'year': None, 'term': '', 'duration': INDEFINITE }
    return next_term()

def next_term() -> dict:
    """ Return the year and term of the next offer, which the form of a new one suggests: the first
    or the second term, the ones of every institution, whichever starts next (TERM_MONTHS) """
    date: datetime.date = today()
    if date.month < TERM_MONTHS[TERMS[1]]:
        return { 'year': date.year, 'term': TERMS[1] }
    return { 'year': date.year + 1, 'term': TERMS[0] }
