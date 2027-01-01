""" The domains of the emails that an institution gives to its people, e.g. ucr.ac.cr. A single
sign-on provider only proves the emails of the domains of its institution (sso.py), so the one of an
institution never takes the accounts of another. A domain is of one institution, and only
administrators write them: who heads an institution could claim the ones of others. See "Domains of
the institutions" in design/readme.adoc """
import re

import wtforms
from flask_babel import gettext, lazy_gettext
from wtforms import validators

from db import db
from forms import HOST_PATTERN
from units.academic_unit import MAX_DOMAIN_LENGTH, AcademicUnit, InstitutionDomain

# Most domains of an institution
MAX_DOMAINS = 20
# Domains where anybody gets an email, which are of no institution
PUBLIC_DOMAINS = frozenset(('aol.com', 'gmail.com', 'gmx.com', 'googlemail.com', 'hotmail.com',
    'hotmail.es', 'icloud.com', 'live.com', 'mail.com', 'me.com', 'msn.com', 'outlook.com',
    'outlook.es', 'proton.me', 'protonmail.com', 'yahoo.com', 'yahoo.es', 'zoho.com'))

def email_domain(email: str) -> str:
    """ Return the domain of the email, in lowercase, or an empty text if it has none """
    return email.rpartition('@')[2].lower() if '@' in email else ''

class DomainsField(wtforms.StringField):
    """ The domains of an institution, a list in lowercase, written with commas or spaces between
    them """
    # The list, or None if the request has no such field and the institution is new
    data = None

    def __init__(self, **kwargs):
        super().__init__(lazy_gettext('Email domains'), **kwargs)

    def _value(self) -> str:
        return ', '.join(self.data or ())

    def process_formdata(self, valuelist: list):
        """ Take the domains of the text, each one once and in order. People also write them with
        the at sign of the emails """
        if valuelist:
            self.data = sorted({ domain.removeprefix('@')
                for domain in re.findall(r'[^\s,;]+', valuelist[0].lower()) })

    def pre_validate(self, form):
        """ Check that the domains are names of hosts where not everybody gets an email, and not too
        many. WTForms calls it """
        domains = self.data or []
        if len(domains) > MAX_DOMAINS:
            raise validators.ValidationError(gettext('An institution has at most %(count)d email'
                ' domains.', count=MAX_DOMAINS))
        for domain in domains:
            if len(domain) > MAX_DOMAIN_LENGTH or not HOST_PATTERN.fullmatch(domain):
                raise validators.ValidationError(gettext('Write domains as ucr.ac.cr, with a comma'
                    ' between them.'))
            if domain in PUBLIC_DOMAINS:
                raise validators.ValidationError(gettext('Anybody gets an email of %(domain)s, so'
                    ' it is of no institution.', domain=domain))

    def check_owner(self, institution: AcademicUnit):
        """ Add an error to the field if another institution has any of the domains """
        # A new institution has no id, and comparing with None would find nothing
        taken = db.select(InstitutionDomain.domain, AcademicUnit).join(AcademicUnit).where(
            InstitutionDomain.domain.in_(self.data or []),
            InstitutionDomain.institution_id != (institution.id or 0))
        for domain, owner in db.session.execute(taken):
            self.errors.append(gettext('The domain %(domain)s is the one of %(unit)s.',
                domain=domain, unit=owner.full_name()))
