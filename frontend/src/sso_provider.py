""" The OpenID Connect providers of single sign-on and the accounts of the users in them (sso.py
logs users in). Each provider authenticates the people of an institution (units/academic_unit.py),
and only with the emails of its domains (units/institution_domain.py). See "Single sign-on (SSO)" in
design/readme.adoc """
import datetime
import re

from flask import current_app as app
from flask_babel import lazy_gettext

from db import db
from units.academic_unit import AcademicUnit
from users import MAX_USERNAME_LENGTH

# Aliases of providers name them in URLs (/login/sso/ucr) and in SSO_CLIENT_SECRETS
ALIAS_PATTERN = re.compile(r'[a-z0-9][a-z0-9-]{0,31}')
# States of a provider: disabled ones do not work, testing ones work only for who knows their
# login URL (a controlled test in production), and active ones are offered in the login page
STATUSES = {
    'disabled': lazy_gettext('Disabled'),
    'testing': lazy_gettext('Testing'),
    'active': lazy_gettext('Active'),
}

class SsoProvider(db.Model):
    """ An OpenID Connect provider that users may log in with, configured by administrators """
    __tablename__ = 'sso_providers'
    # Providers are identified using incremental integer numbers
    id = db.Column(db.Integer, primary_key=True)
    # Short name for URLs and SSO_CLIENT_SECRETS, e.g. 'ucr'. It cannot change, because it is in
    # the callback URL registered in the provider
    alias = db.Column(db.String(32), unique=True, nullable=False)
    # Name shown in the login button, e.g. 'Universidad de Costa Rica'
    name = db.Column(db.String(64), nullable=False)
    # The institution whose people the provider authenticates, which may have several ones. It only
    # proves the emails of its domains (AcademicUnit.domains). An institution with providers is not
    # deleted
    institution_id = db.Column(db.Integer, db.ForeignKey('academic_units.id'), nullable=False,
        index=True)
    # One of STATUSES
    status = db.Column(db.String(8), nullable=False, default='disabled')
    # URL of the discovery document of the provider (.well-known/openid-configuration)
    discovery_url = db.Column(db.String(512), nullable=False)
    # Client ID given by the team of the provider. The secret is in SSO_CLIENT_SECRETS
    client_id = db.Column(db.String(256), nullable=False)
    # Scopes requested, separated by spaces
    scopes = db.Column(db.String(256), nullable=False, default='openid profile email')
    # Claim with the email of the user, which is their username (some providers send 'mail')
    email_claim = db.Column(db.String(256), nullable=False, default='email')
    # True if the emails of its domains are trusted even without email_verified, e.g. an
    # institution that assigns them. Only verified emails link existing accounts or create new ones
    trust_emails = db.Column(db.Boolean, nullable=False, default=False)
    # True if users without an account in VygOJ get one (as students or professors) at their first
    # login, otherwise only existing users may log in with the provider
    allow_new_users = db.Column(db.Boolean, nullable=False, default=False)
    # Claim that tells professors from students, e.g. 'groups', and its values that mean professor,
    # separated by commas. New users are students if it is empty or has none of those values
    professor_claim = db.Column(db.String(256), nullable=False, default='')
    professor_values = db.Column(db.String(512), nullable=False, default='')
    institution = db.relationship(AcademicUnit)

    def __repr__(self):
        """ Readable string representation for debugging/testing """
        return f'<SsoProvider {self.alias}>'

    @staticmethod
    def find(alias: str, usable: bool = False) -> 'SsoProvider | None':
        """ Return the provider of the given alias, or None. If usable, disabled ones are None """
        if not isinstance(alias, str) or not ALIAS_PATTERN.fullmatch(alias):
            return None
        provider = db.session.scalar(db.select(SsoProvider).filter_by(alias=alias))
        return None if usable and provider and provider.status == 'disabled' else provider

    @staticmethod
    def listed() -> list:
        """ Return the providers offered in the login page, by name """
        return db.session.scalars(db.select(SsoProvider).filter_by(status='active')
            .order_by(SsoProvider.name)).all()

    def secret(self) -> str | None:
        """ Return the client secret of this provider in config.py, or None """
        secret = app.config['SSO_CLIENT_SECRETS'].get(self.alias)
        return secret if isinstance(secret, str) and secret else None

    def infer_role(self, claims: dict) -> str:
        """ Return the role of a new user with the given claims: professor if the professor claim
        has one of the professor values, otherwise student. Never admin """
        professor_values = {value.strip() for value in self.professor_values.split(',')} - {''}
        if not self.professor_claim or not professor_values:
            return 'student'
        value = claim(claims, self.professor_claim)
        values = value if isinstance(value, list) else [value]
        is_professor = any(isinstance(item, str) and item in professor_values for item in values)
        return 'professor' if is_professor else 'student'

class UserIdentity(db.Model):
    """ An account of a user in a provider: the issuer and subject (sub) of its ID tokens, which
    OpenID Connect guarantees unique and stable, unlike emails and usernames """
    __tablename__ = 'user_identities'
    __table_args__ = (db.UniqueConstraint('issuer', 'subject'),)
    # Identities are identified using incremental integer numbers
    id = db.Column(db.Integer, primary_key=True)
    # The user of VygOJ of this identity. Deleting the user deletes their identities
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
        nullable=False, index=True)
    # Alias of the provider that linked the identity, shown to administrators
    provider = db.Column(db.String(32), nullable=False)
    # Issuer (iss) and subject (sub) of the ID tokens of the user
    issuer = db.Column(db.String(512), nullable=False)
    subject = db.Column(db.String(256), nullable=False)
    # The institution that authenticated the user the last time that it proved their email, that
    # email, in lowercase, and when. It tells neither that they study nor that they work there. They
    # stay when the provider is deleted, and the institution is forgotten when it is deleted
    institution_id = db.Column(db.Integer, db.ForeignKey('academic_units.id', ondelete='SET NULL'),
        index=True)
    email = db.Column(db.String(MAX_USERNAME_LENGTH), index=True)
    verified_at = db.Column(db.DateTime(timezone=True))
    # Access the identities of a user from the User model
    user = db.relationship('User', backref=db.backref('identities', passive_deletes=True))

    def prove(self, provider: SsoProvider, email: str):
        """ Keep that the provider proved the email now, in the transaction of the request. Another
        user who proved it before, whose institution gave it to this one, does not have it anymore.
        The identity has an id """
        db.session.execute(db.update(UserIdentity).where(UserIdentity.email == email,
            UserIdentity.user_id != self.user_id).values(email=None))
        self.institution_id, self.email = provider.institution_id, email
        self.verified_at = datetime.datetime.now(datetime.timezone.utc)

def institutions_with_providers() -> set:
    """ Return the ids of the institutions that have providers, which are not deleted """
    return set(db.session.scalars(db.select(SsoProvider.institution_id).distinct()))

def claim(claims: dict, path: str):
    """ Return the claim of the given name, or path of names nested in objects, or None """
    value = claims
    for name in path.split('.'):
        if not isinstance(value, dict):
            return None
        value = value.get(name)
    return value
