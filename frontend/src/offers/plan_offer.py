""" The offers of courses of the academic units (#249): the sections that a unit opens in a term for
the students of one of its study plans. Who heads the unit makes the offer little by little, so it
is in preparation, and only the unit sees it, until they publish it. See "Offers of courses" in
design/readme.adoc """
import datetime

from flask_babel import lazy_gettext

from courses.course_section import DURATIONS, INDEFINITE, MAX_WEEKS, MIN_WEEKS, TERMS
from courses.repo_course import now
from courses.section_calendar import today
from db import db, is_id
from degrees.degree import TERM_MONTHS, Degree, StudyPlan
from units.academic_unit import AcademicUnit

# Most offers of a study plan, three terms a year for more years than a plan lasts
MAX_OFFERS = 100
# Most sections of an offer
MAX_OFFER_SECTIONS = 1000
# Durations of the sections of an offer, the ones of DURATIONS that last a term
OFFER_DURATIONS = { value: name for value, name in DURATIONS.items() if value != INDEFINITE }
# States of the offers, as {value: name}
OFFER_STATES = {
    'preparation': lazy_gettext('In preparation'),
    'published': lazy_gettext('Published'),
}

class PlanOffer(db.Model):
    """ The offer of a study plan in a term """
    __tablename__ = 'plan_offers'
    __table_args__ = (
        db.UniqueConstraint('plan_id', 'year', 'term', name='plan_offers_term_key'),
        db.CheckConstraint(f'weeks BETWEEN {MIN_WEEKS} AND {MAX_WEEKS}',
            name='plan_offers_weeks_check'),
    )
    id = db.Column(db.Integer, primary_key=True)
    # A plan with offers is not deleted
    plan_id = db.Column(db.Integer, db.ForeignKey('study_plans.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    # One of TERMS
    term = db.Column(db.String(3), nullable=False)
    # What the sections of the offer start with: the first day of their lessons, or None if it is
    # not known yet, a key of OFFER_DURATIONS, and their weeks, or None for the ones that the form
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

    def term_name(self) -> str:
        """ Return the year and term of the offer, as the ones of a section, e.g. 2027-I """
        return f'{self.year}-{self.term}'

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

def offers_of(unit: AcademicUnit) -> dict:
    """ Return the offers of the study plans of the unit, from the last term to the first one, as
    {plan id: [PlanOffer]}, without the plans that have none """
    offers = {}
    for offer in db.session.scalars(db.select(PlanOffer).join(StudyPlan).join(Degree)
            .where(Degree.unit_id == unit.id)
            .order_by(PlanOffer.year.desc(), PlanOffer.term.desc())):
        offers.setdefault(offer.plan_id, []).append(offer)
    return offers

def next_term() -> dict:
    """ Return the year and term of the next offer, which the form of a new one suggests: the first
    or the second term, the ones of every institution, whichever starts next (TERM_MONTHS) """
    date: datetime.date = today()
    if date.month < TERM_MONTHS[TERMS[1]]:
        return { 'year': date.year, 'term': TERMS[1] }
    return { 'year': date.year + 1, 'term': TERMS[0] }
