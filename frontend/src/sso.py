""" Single sign-on (SSO): users log in with an OpenID Connect (OIDC) provider, such as the one of
a university, instead of a password of VygOJ. Administrators add the providers in /admin/users,
each one for the people of an institution, and their client secrets are written in config.py
(SSO_CLIENT_SECRETS). Authlib does the protocol:
discovery, Authorization Code Flow with PKCE, state, nonce, and the validation of the ID token
(signature with the keys of the provider, issuer, audience, and expiration) """
import re
import time
import urllib.parse

import flask
from flask import current_app as app
import flask_wtf
from flask_babel import gettext, lazy_gettext
import wtforms
from wtforms import validators
import requests
from sqlalchemy.exc import IntegrityError
from authlib.common.errors import AuthlibBaseError
from authlib.integrations.flask_client import FlaskIntegration, FlaskOAuth2App
from joserfc.errors import JoseError

from db import commit_unique, db
from activity_log import log_event
from courses.section_invitation import SectionInvitation
from forms import choices
from login_tasks import after_login
from sso_provider import ALIAS_PATTERN, STATUSES, SsoProvider, UserIdentity, claim
from units.academic_unit import AcademicUnit, institutions
from units.institution_domain import email_domain
from users import (MAX_FULLNAME_LENGTH, MAX_USERNAME_LENGTH, User, require_admin, safe_next_url,
    start_session, suspended_message, title_name)

# Names of claims, or paths to claims nested in objects, e.g. realm_access.roles of Keycloak
CLAIM_PATTERN = re.compile(r'[A-Za-z_][\w-]{0,63}(\.[A-Za-z_][\w-]{0,63}){0,3}')
# Scopes requested to providers, separated by spaces. openid is required by OIDC
SCOPE_PATTERN = re.compile(r'[\w:./-]+')
# Path of the discovery document of OIDC, added to issuer URLs that lack it
DISCOVERY_PATH = '/.well-known/openid-configuration'
# Seconds to connect to a provider and to wait for its answer (discovery, keys, and tokens)
PROVIDER_TIMEOUT = (5, 10)
# Seconds that the discovery document and the keys of a provider are reused before downloading
# them again. Authlib also downloads the keys again when a token is signed with a new key
METADATA_TTL = 6 * 60 * 60

# Prefix of the names of the clients, and of the data that Authlib keeps in the session for them
CLIENT_PREFIX = 'sso_'
STATE_PREFIX = f'_state_{CLIENT_PREFIX}'

# Errors of a login with a provider: protocol, invalid tokens, network, and invalid answers
LOGIN_ERRORS = (AuthlibBaseError, JoseError, requests.exceptions.RequestException, ValueError,
    RuntimeError)

# OpenID Connect client ---------------------------------------------------------------------------

# Clients of the providers, reused while their configuration does not change, so the discovery
# document and keys are downloaded once in a while: {alias: (configuration, time, client)}. Each
# gunicorn worker has its own copy
_clients = {}

def oidc_client(provider: SsoProvider) -> FlaskOAuth2App:
    """ Return the Authlib client of the given provider """
    secret = provider.secret()
    configuration = (provider.discovery_url, provider.client_id, secret, provider.scopes)
    cached = _clients.get(provider.alias)
    if cached and cached[0] == configuration and time.monotonic() - cached[1] < METADATA_TTL:
        return cached[2]
    client_kwargs = {
        'scope': provider.scopes,
        'code_challenge_method': 'S256',
        'default_timeout': PROVIDER_TIMEOUT,
    }
    # Public clients have no secret, PKCE alone proves that the code is theirs
    if not secret:
        client_kwargs['token_endpoint_auth_method'] = 'none'
    name = CLIENT_PREFIX + provider.alias
    client = FlaskOAuth2App(FlaskIntegration(name), name=name, client_id=provider.client_id,
        client_secret=secret, server_metadata_url=provider.discovery_url,
        client_kwargs=client_kwargs)
    _clients[provider.alias] = (configuration, time.monotonic(), client)
    return client

def site_url_for(endpoint: str, **values) -> str:
    """ Return the full URL of the given endpoint in SITE_URL, or in the address of the request
    if SITE_URL is empty. Callback URLs must match the ones registered in the provider """
    site_url = app.config['SITE_URL']
    if site_url:
        return site_url.rstrip('/') + flask.url_for(endpoint, **values)
    return flask.url_for(endpoint, _external=True, **values)

# Login -------------------------------------------------------------------------------------------

class SsoLoginError(Exception):
    """ A user authenticated by a provider cannot log in VygOJ. The message is shown to the user,
    and the reason is logged """
    def __init__(self, message: str, reason: str):
        super().__init__(message)
        self.message = message
        self.reason = reason

class SsoController:
    """ Logs users in with single sign-on providers """

    @staticmethod
    def start(alias: str):
        """ Send the user to the login page of the provider, to come back to the callback. Only
        GET: a redirect after a form POST would break the form-action rule of the CSP """
        provider = SsoProvider.find(alias, usable=True)
        if not provider:
            flask.abort(404)
        next_url = safe_next_url(flask.request.args.get('next'))
        # Authlib keeps the state, nonce, and PKCE verifier of each login in the session cookie
        # for an hour. Only the last login is kept, so abandoned ones do not make it grow
        for name in [name for name in flask.session if name.startswith(STATE_PREFIX)]:
            flask.session.pop(name)
        try:
            response = oidc_client(provider).authorize_redirect(
                site_url_for('sso_callback', alias=provider.alias))
        except LOGIN_ERRORS:
            app.logger.exception('could not start the login with provider %s', provider.alias)
            return SsoController.fail(provider, 'provider not available', gettext(
                'Could not connect with %(provider)s. Try again later.', provider=provider.name))
        flask.session['sso_next'] = next_url
        return response

    @staticmethod
    def callback(alias: str):
        """ The provider sent the user back: get the ID token and log in its user """
        provider = SsoProvider.find(alias, usable=True)
        if not provider:
            flask.abort(404)
        next_url = safe_next_url(flask.session.pop('sso_next', None))
        try:
            token = oidc_client(provider).authorize_access_token()
            claims = token.get('userinfo')
            if not claims:
                raise ValueError('the provider sent no ID token')
            db_user = SsoController.find_user(provider, claims)
        except SsoLoginError as error:
            return SsoController.fail(provider, error.reason, error.message)
        except LOGIN_ERRORS as error:
            # The user pressed cancel in the login page of the provider
            if isinstance(error, AuthlibBaseError) and error.error == 'access_denied':
                return SsoController.fail(provider, 'cancelled', gettext('Login cancelled.'))
            app.logger.exception('could not log in with provider %s', provider.alias)
            return SsoController.fail(provider, 'invalid answer', gettext(
                'Could not log in with %(provider)s. Try again later.', provider=provider.name))
        if db_user.status != 'active':
            return SsoController.fail(provider, 'suspended', suspended_message())
        response = start_session(db_user, next_url, provider.alias)
        after_login(db_user)
        return response

    @staticmethod
    def fail(provider: SsoProvider, reason: str, message: str):
        """ Log the failed login, and go back to the login page with the given message """
        log_event('login_failed', { 'provider': provider.alias, 'reason': reason }, role=None)
        flask.flash(message, 'error')
        return flask.redirect(flask.url_for('user'))

    @staticmethod
    def find_user(provider: SsoProvider, claims: dict) -> User:
        """ Return the user of the given claims of the ID token: the one linked to its identity,
        or else the one with its email, which is linked, or else a new one if the provider allows
        it or a professor invited that email to a section. Raise SsoLoginError if the user cannot
        log in """
        issuer, subject = claims.get('iss'), claims.get('sub')
        if not (isinstance(issuer, str) and 0 < len(issuer) <= 512
                and isinstance(subject, str) and 0 < len(subject) <= 256):
            raise ValueError('invalid issuer or subject in the ID token')
        identity = db.session.scalar(db.select(UserIdentity)
            .filter_by(issuer=issuer, subject=subject))
        if identity:
            email = SsoController.current_email(provider, claims)
            if email:
                identity.prove(provider, email)
                db.session.commit()
            return identity.user
        email = SsoController.verified_email(provider, claims)
        # Usernames of existing users are often their emails too
        db_user = db.session.scalar(db.select(User).filter(db.or_(
            db.func.lower(User.username) == email, db.func.lower(User.email) == email)))
        if db_user and 'admin' in db_user.roles:
            # Administrators can do everything, an account of a provider must not take theirs
            raise SsoLoginError(gettext('Administrators log in with their password.'),
                'administrator')
        # The provider verified that the user is the owner of the email that the professor wrote
        invited = not db_user and bool(SectionInvitation.pending_to([email]))
        if not db_user and not provider.allow_new_users and not invited:
            raise SsoLoginError(gettext('Your account of %(provider)s is not registered in '
                'VygOJ. Ask your professor.', provider=provider.name), 'not registered')
        created = not db_user
        if created:
            db_user = User(username=email, email=email, fullname=full_name(claims, email),
                roles=[provider.infer_role(claims)])
            db.session.add(db_user)
        identity = UserIdentity(user=db_user, provider=provider.alias, issuer=issuer,
            subject=subject)
        db.session.add(identity)
        try:
            # A new user gets their id, which tells them from the others who proved the email
            db.session.flush()
            identity.prove(provider, email)
            db.session.commit()
        except IntegrityError as error:
            # Another login of the same user created it at the same time
            db.session.rollback()
            raise SsoLoginError(gettext('Could not log in with %(provider)s. Try again.',
                provider=provider.name), 'concurrent login') from error
        if created:
            log_event('user_create', { 'source': 'sso', 'provider': provider.alias,
                **({ 'invited': True } if invited else {}) }, user=db_user.username,
                role=db_user.roles)
        return db_user

    @staticmethod
    def verified_email(provider: SsoProvider, claims: dict) -> str:
        """ Return the email of the given claims in lowercase, if it is valid, of a domain of the
        institution of the provider, and the provider verified it. Raise SsoLoginError otherwise,
        because an unverified email, or one of another institution, could take the account of its
        owner """
        email = claim(claims, provider.email_claim)
        email = email.strip().lower() if isinstance(email, str) else ''
        if not 3 <= len(email) <= MAX_USERNAME_LENGTH or '@' not in email:
            raise SsoLoginError(gettext('%(provider)s did not send your email. Ask the '
                'administrator.', provider=provider.name), 'no email')
        if email_domain(email) not in provider.institution.email_domains():
            raise SsoLoginError(gettext('Your email is not of %(institution)s. Log in with the'
                ' account that it gave you.', institution=provider.institution.full_name()),
                'email domain')
        if claims.get('email_verified') is not True and not provider.trust_emails:
            raise SsoLoginError(gettext('Your email is not verified by %(provider)s.',
                provider=provider.name), 'email not verified')
        return email

    @staticmethod
    def current_email(provider: SsoProvider, claims: dict) -> str | None:
        """ Return the verified email of the given claims, which may be newer than the one of the
        account linked to their identity, or None if they have none. Who is linked already logs in
        without it """
        try:
            return SsoController.verified_email(provider, claims)
        except SsoLoginError:
            return None

def full_name(claims: dict, email: str) -> str:
    """ Return the full name of the given claims, or the email if they have none. Some providers
    send names in uppercase, which title_name() converts to title case """
    name = claims.get('name')
    if not isinstance(name, str) or not name.strip():
        parts = [claims.get('given_name'), claims.get('family_name')]
        name = ' '.join(part for part in parts if isinstance(part, str))
    return title_name(name.strip()[:MAX_FULLNAME_LENGTH]) or email

# Administration ----------------------------------------------------------------------------------

def discovery_url(url: str) -> str:
    """ Return the discovery URL of the given issuer URL, or the URL if it is a discovery one """
    url = url.strip()
    return url if url.endswith(DISCOVERY_PATH) else url.rstrip('/') + DISCOVERY_PATH

def check_discovery_url(_form, field):
    """ Accept only HTTPS URLs, because the provider sends the keys that validate tokens. Plain
    HTTP is accepted for providers in this computer, to test with a local Keycloak """
    parts = urllib.parse.urlsplit(discovery_url(field.data or ''))
    local = parts.hostname in ('localhost', '127.0.0.1', '::1')
    if not parts.hostname or not (parts.scheme == 'https' or parts.scheme == 'http' and local):
        raise validators.ValidationError(lazy_gettext('Write an https:// URL'))

def check_institution(form, field):
    """ The institution exists, and it has the domains of its emails if the provider works, since
    nobody could log in for the first time without them """
    institution = AcademicUnit.find(field.data)
    if institution is None:
        raise validators.ValidationError(gettext('Choose an institution.'))
    if form.status.data != 'disabled' and not institution.domains:
        raise validators.ValidationError(gettext('Write the email domains of %(institution)s in its'
            ' settings first, or leave the provider disabled.',
            institution=institution.full_name()))

def check_scopes(_form, field):
    """ Scopes are names separated by spaces, and openid is required """
    scopes = (field.data or '').split()
    if 'openid' not in scopes or not all(SCOPE_PATTERN.fullmatch(scope) for scope in scopes):
        raise validators.ValidationError(lazy_gettext(
            'Write scopes separated by spaces, including openid'))

def check_claim(_form, field):
    """ Claims are names, or names separated by dots for nested claims """
    if field.data and not CLAIM_PATTERN.fullmatch(field.data):
        raise validators.ValidationError(lazy_gettext(
            'Write a claim name, or names separated by dots'))

class SsoProviderForm(flask_wtf.FlaskForm):
    """ Lets administrators add or change a provider. Sizes are the ones of the columns """
    alias = wtforms.StringField(lazy_gettext('Alias'), validators=[validators.DataRequired(),
        validators.Regexp(ALIAS_PATTERN.pattern + '$', message=lazy_gettext(
            'Use up to 32 lowercase letters, digits, and hyphens'))])
    name = wtforms.StringField(lazy_gettext('Name'), validators=[validators.DataRequired(),
        validators.Length(max=64)])
    # The options are the institutions of the database (edit_provider())
    institution_id = wtforms.SelectField(lazy_gettext('Institution'), coerce=int, choices=[],
        validators=[check_institution])
    status = wtforms.RadioField(lazy_gettext('Status'), choices=choices(STATUSES.items()),
        default='disabled')
    discovery_url = wtforms.URLField(lazy_gettext('Discovery URL or issuer'),
        validators=[validators.DataRequired(), validators.Length(max=480), check_discovery_url])
    client_id = wtforms.StringField(lazy_gettext('Client ID'),
        validators=[validators.DataRequired(), validators.Length(max=256)])
    scopes = wtforms.StringField(lazy_gettext('Scopes'), default='openid profile email',
        validators=[validators.DataRequired(), validators.Length(max=256), check_scopes])
    email_claim = wtforms.StringField(lazy_gettext('Email claim'), default='email',
        validators=[validators.DataRequired(), validators.Length(max=256), check_claim])
    trust_emails = wtforms.BooleanField(lazy_gettext(
        'Trust the emails of the domains of the institution even if the provider does not mark them'
        ' as verified'))
    allow_new_users = wtforms.BooleanField(lazy_gettext(
        'Create an account for users who are not registered in VygOJ'))
    professor_claim = wtforms.StringField(lazy_gettext('Professor claim'),
        validators=[validators.Length(max=256), check_claim])
    professor_values = wtforms.StringField(lazy_gettext('Professor values'),
        validators=[validators.Length(max=512)])
    save = wtforms.SubmitField(lazy_gettext('Save'))

class SsoAdminController:
    """ Lets administrators manage the providers. The users page that lists them is in admin.py """

    @staticmethod
    def edit_provider(alias: str = None):
        """ Show the form of a new provider, or of the provider of the given alias, and save it """
        require_admin()
        provider = SsoProvider.find(alias) if alias else SsoProvider()
        if not provider:
            flask.abort(404)
        # The columns of a new provider are empty, and would replace the defaults of the form
        form = SsoProviderForm(obj=provider if alias else None)
        # Nobody chose the institution of a new provider yet
        form.institution_id.choices = choices([*([] if alias else [(0, gettext('Choose one'))]),
            *((unit.id, unit.full_name()) for unit in institutions())])
        if alias:
            # The alias is in the callback URL registered in the provider, so it cannot change
            form.alias.data = alias
        if form.validate_on_submit():
            if not alias and SsoProvider.find(form.alias.data):
                form.alias.errors.append(gettext('Another provider has this alias'))
            else:
                return SsoAdminController.save_provider(form, provider, alias)
        return flask.render_template('sso_provider.html', it={
            'title': provider.name if alias else gettext('New SSO provider'),
            'user': flask.session.get('user'),
            'form': form,
            'alias': alias,
            # The one whose email domains the page shows, or None in a new provider
            'institution': provider.institution,
            'callback_url': site_url_for('sso_callback', alias=alias) if alias else None,
            'login_url': site_url_for('sso_login', alias=alias) if alias else None,
            'has_secret': bool(alias and provider.secret()),
            'breadcrumbs': [{ 'href': flask.url_for('get_users_admin'), 'text': gettext('Users') }],
        })

    @staticmethod
    def save_provider(form: SsoProviderForm, provider: SsoProvider, alias: str | None):
        """ Store the provider with the data of the valid form """
        provider.alias = alias or form.alias.data
        provider.name = form.name.data.strip()
        provider.institution_id = form.institution_id.data
        provider.status = form.status.data
        provider.discovery_url = discovery_url(form.discovery_url.data)
        provider.client_id = form.client_id.data.strip()
        provider.scopes = ' '.join(form.scopes.data.split())
        provider.email_claim = form.email_claim.data
        provider.trust_emails = form.trust_emails.data
        provider.allow_new_users = form.allow_new_users.data
        provider.professor_claim = form.professor_claim.data or ''
        provider.professor_values = ', '.join(value.strip() for value
            in (form.professor_values.data or '').split(',') if value.strip())
        if not alias:
            db.session.add(provider)
        if not commit_unique():
            flask.flash(gettext('The provider was not saved: its institution was deleted, or'
                ' another provider has its alias. Try again.'), 'error')
            return flask.redirect(flask.url_for('get_users_admin'))
        log_event('sso_provider', { 'action': 'update' if alias else 'add',
            'provider': provider.alias, 'status': provider.status,
            'institution_id': provider.institution_id })
        flask.flash(gettext('Provider %(provider)s saved.', provider=provider.name), 'success')
        # A new provider shows its callback URL, to send it to the team of the provider
        return flask.redirect(flask.url_for('edit_sso_provider', alias=provider.alias))

    @staticmethod
    def delete_provider(alias: str):
        """ Remove the provider of the given alias. The identities of its users are kept, so they
        are linked again if the provider is added back with the same issuer """
        require_admin()
        provider = SsoProvider.find(alias)
        if not provider:
            flask.abort(404)
        db.session.delete(provider)
        db.session.commit()
        _clients.pop(alias, None)
        log_event('sso_provider', { 'action': 'delete', 'provider': alias })
        flask.flash(gettext('Provider %(provider)s deleted.', provider=provider.name), 'warning')
        return flask.redirect(flask.url_for('get_users_admin'))
