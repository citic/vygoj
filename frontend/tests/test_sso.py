""" Single sign-on: the login with an OpenID Connect provider, with a fake client of Authlib in
place of the provider, which answers the claims of the ID token that a test chooses. Who logs in,
who is linked, who is created, and who is rejected. See "Single sign-on (SSO)" in
design/readme.adoc """
import flask
import pytest
import requests
from authlib.integrations.base_client.errors import OAuthError
from joserfc.errors import BadSignatureError

import conftest
import support
import sso
from db import db
from sso_provider import SsoProvider, UserIdentity
from users import User

app = conftest.app
ISSUER = 'https://sso.example.com/realms/ucr'

class FakeOidcClient:
    """ Client of a provider that sends users to its login page and back with the claims of a
    test, or the error of a test """

    def __init__(self):
        self.claims = {}
        self.error = None
        self.redirect_uri = None

    def authorize_redirect(self, redirect_uri: str):
        """ Send the user to the login page of the provider """
        if isinstance(self.error, requests.exceptions.RequestException):
            raise self.error
        self.redirect_uri = redirect_uri
        return flask.redirect('https://sso.example.com/auth')

    def authorize_access_token(self) -> dict:
        """ Return the token of the user who came back, or raise the error of the test """
        if self.error:
            raise self.error
        return { 'userinfo': self.claims }

@pytest.fixture(name='provider')
def fixture_provider(database, monkeypatch): # pylint: disable=unused-argument
    """ An active provider of TEST_INSTITUTION that creates users, with a fake client """
    with app.app_context():
        institution_id = support.default_institution().id
        db.session.commit()
    support.set_domains(app, institution_id, 'ucr.ac.cr')
    support.add_provider(app, institution_id, allow_new_users=True, professor_claim='groups',
        professor_values='teachers, staff')
    client = FakeOidcClient()
    monkeypatch.setattr(sso, 'oidc_client', lambda provider: client)
    return client

def claims(email: str = 'Ana.Mora@ucr.ac.cr', **fields) -> dict:
    """ Return the claims of an ID token with a verified email """
    return { 'iss': ISSUER, 'sub': 'subject-1', 'email': email, 'email_verified': True,
        'name': 'ANA MORA', **fields }

def sso_login(client, provider, token_claims: dict, next_url: str = None, alias: str = 'ucr'):
    """ Log in with the provider, which answers the given claims, and return the response of the
    callback """
    url = f'/login/sso/{alias}' + (f'?next={next_url}' if next_url else '')
    response = client.get(url)
    assert response.status_code == 302, response.status_code
    provider.claims = token_claims
    return client.get(f'/login/sso/{alias}/callback?code=x&state=y')

def logged_username(client) -> str | None:
    """ Return the username of the session, or None """
    with client.session_transaction(base_url=support.BASE_URL) as session:
        return (session.get('user') or {}).get('email')

def set_provider(**values):
    """ Change the provider in the database """
    with app.app_context():
        db.session.execute(db.update(SsoProvider).filter_by(alias='ucr').values(**values))
        db.session.commit()

def test_login_page_lists_active_providers(client, provider):
    """ The login page offers the active providers only """
    assert provider
    assert '/login/sso/ucr' in client.get('/user').text
    set_provider(status='testing')
    assert '/login/sso/ucr' not in client.get('/user').text

def test_new_user(client, provider, log_events, data_folder):
    """ A provider that creates users makes one with the email as username, the name in title
    case, and the role of the professor rule; then logs it in """
    response = sso_login(client, provider, claims(groups=['staff']), '/help')
    assert response.status_code == 302 and response.headers['Location'] == '/help'
    assert provider.redirect_uri == 'https://localhost/login/sso/ucr/callback'
    assert logged_username(client) == 'ana.mora@ucr.ac.cr'
    with app.app_context():
        user = db.session.scalar(db.select(User))
        assert (user.username, user.email, user.fullname, user.roles, user.password_hash) == (
            'ana.mora@ucr.ac.cr', 'ana.mora@ucr.ac.cr', 'Ana Mora', ['professor'], None)
        assert db.session.scalar(db.select(UserIdentity.subject)) == 'subject-1'
    assert log_events('user_create')[0]['data'] == { 'source': 'sso', 'provider': 'ucr' }
    assert log_events('login')[0]['data'] == { 'provider': 'ucr' }
    assert (data_folder / 'user' / 'ana.mora@ucr.ac.cr' / 'student_repo' / 'HEAD').exists()

def test_site_url_makes_the_callback(client, provider, monkeypatch):
    """ Behind a reverse proxy, the callback URL is the one of SITE_URL """
    monkeypatch.setitem(app.config, 'SITE_URL', 'https://vygoj.example.com/')
    client.get('/login/sso/ucr')
    assert provider.redirect_uri == 'https://vygoj.example.com/login/sso/ucr/callback'

def test_identity_finds_its_user(client, provider, make_user):
    """ The issuer and subject find the user, even if their email changed """
    make_user('ann', email='ana.mora@ucr.ac.cr')
    sso_login(client, provider, claims())
    client.logout()
    sso_login(client, provider, claims('new.email@ucr.ac.cr', email_verified=False))
    assert logged_username(client) == 'ann'

@pytest.mark.parametrize('fields', [{ 'username': 'ana.mora@ucr.ac.cr' },
    { 'username': 'ann', 'email': 'ANA.MORA@ucr.ac.cr' }])
def test_email_links_existing_users(client, provider, make_user, fields):
    """ A user with the email as username or email is linked, ignoring case """
    make_user(**fields)
    sso_login(client, provider, claims())
    assert logged_username(client) == fields['username']
    assert support.count(app, User) == 1 and support.count(app, UserIdentity) == 1

@pytest.mark.parametrize('token_claims, reason', [
    (claims(email_verified=False), 'email not verified'),
    (claims(email_verified='true'), 'email not verified'),
    (claims(email=None), 'no email'),
    (claims(email='not an email'), 'no email'),
    (claims(email='ana.mora@tec.ac.cr'), 'email domain'),
    (claims(email='ana.mora@ecci.ucr.ac.cr'), 'email domain'),
    (claims(email='ana.mora@ucr.ac.cr@tec.ac.cr'), 'email domain'),
    (claims(email='a@' + 'b' * 128), 'no email'),
    (claims(sub=None), 'invalid answer'),
    (claims(iss=''), 'invalid answer'),
    (claims(sub='x' * 257), 'invalid answer'),
    ({}, 'invalid answer'),
])
def test_rejected_claims(client, provider, log_events, token_claims, reason):
    """ Unverified or missing emails, and tokens without issuer or subject, log nobody in """
    response = sso_login(client, provider, token_claims)
    assert response.status_code == 302 and response.headers['Location'] == '/user'
    assert logged_username(client) is None and support.count(app, User) == 0
    assert log_events('login_failed')[0]['data'] == { 'provider': 'ucr', 'reason': reason }

def test_trusted_emails(client, provider):
    """ The emails of a trusted provider need no email_verified """
    set_provider(trust_emails=True)
    sso_login(client, provider, claims(email_verified=False))
    assert logged_username(client) == 'ana.mora@ucr.ac.cr'

def test_emails_of_other_institutions(client, provider, make_user, log_events):
    """ The provider of an institution, though its emails are trusted, never takes the account of
    a user with an email of another one """
    user = make_user('ana.mora@ucr.ac.cr')
    other_id = support.add_unit(app, 'Tecnológico', acronym='TEC')
    support.set_domains(app, other_id, 'tec.ac.cr')
    support.add_provider(app, other_id, 'tec', trust_emails=True, allow_new_users=True)
    sso_login(client, provider, claims(iss='https://sso.tec.ac.cr'), alias='tec')
    assert logged_username(client) is None and support.count(app, UserIdentity) == 0
    assert log_events('login_failed')[0]['data'] == { 'provider': 'tec', 'reason': 'email domain' }
    sso_login(client, provider, claims())
    assert logged_username(client) == user.username

def identity() -> tuple:
    """ Return the institution, the email, and whether the only identity has a date """
    with app.app_context():
        row = db.session.scalars(db.select(UserIdentity)).one()
        return row.institution_id, row.email, row.verified_at is not None

def test_last_proven_email(client, provider):
    """ The identity of a user keeps the last email that the provider proved. Who is linked logs in
    without a valid one too, which is not kept """
    sso_login(client, provider, claims())
    with app.app_context():
        institution_id = support.default_institution().id
    assert identity() == (institution_id, 'ana.mora@ucr.ac.cr', True)
    sso_login(client, provider, claims(email='ana@ucr.ac.cr'))
    assert identity() == (institution_id, 'ana@ucr.ac.cr', True)
    for fields in ({ 'email': 'ana@gmail.com' }, { 'email': 'eve@ucr.ac.cr',
            'email_verified': False }):
        client.logout()
        sso_login(client, provider, claims(**fields))
        assert logged_username(client) == 'ana.mora@ucr.ac.cr'
        assert identity() == (institution_id, 'ana@ucr.ac.cr', True)

def test_unregistered_users(client, provider, log_events):
    """ A provider that does not create users only logs in existing ones """
    set_provider(allow_new_users=False)
    sso_login(client, provider, claims())
    assert logged_username(client) is None
    assert log_events('login_failed')[0]['data']['reason'] == 'not registered'

def test_administrators_are_never_linked(client, provider, make_user, log_events):
    """ An account of a provider never takes the account of an administrator by its email """
    make_user('root', roles=('admin',), email='ana.mora@ucr.ac.cr')
    sso_login(client, provider, claims())
    assert logged_username(client) is None and support.count(app, UserIdentity) == 0
    assert log_events('login_failed')[0]['data']['reason'] == 'administrator'

def test_new_users_are_never_administrators(client, provider):
    """ No claim makes an administrator """
    set_provider(professor_claim='groups', professor_values='admin')
    sso_login(client, provider, claims(groups=['admin'], roles=['admin']))
    with app.app_context():
        assert db.session.scalar(db.select(User.roles)) == ['professor']

def test_suspended_users(client, provider, make_user, log_events):
    """ Suspended users cannot log in with a provider """
    make_user('ann', email='ana.mora@ucr.ac.cr', status='suspended')
    sso_login(client, provider, claims())
    assert logged_username(client) is None
    assert log_events('login_failed')[0]['data']['reason'] == 'suspended'

@pytest.mark.parametrize('error, reason', [(OAuthError('access_denied'), 'cancelled'),
    (OAuthError('mismatching_state'), 'invalid answer'),
    (BadSignatureError(), 'invalid answer'), (requests.exceptions.Timeout(), 'invalid answer'),
    (ValueError('invalid nonce'), 'invalid answer')])
def test_errors_of_the_provider(client, provider, log_events, error, reason):
    """ Cancelled logins and invalid answers log nobody in, with a generic message """
    client.get('/login/sso/ucr')
    provider.error = error
    response = client.get('/login/sso/ucr/callback')
    assert response.status_code == 302 and logged_username(client) is None
    assert log_events('login_failed')[0]['data'] == { 'provider': 'ucr', 'reason': reason }

def test_provider_not_available(client, provider, log_events):
    """ A provider that does not answer sends the user back to the login page """
    provider.error = requests.exceptions.ConnectionError('no route to sso.example.com')
    response = client.get('/login/sso/ucr')
    assert response.status_code == 302 and response.headers['Location'] == '/user'
    assert log_events('login_failed')[0]['data']['reason'] == 'provider not available'
    assert 'sso.example.com' not in str(client.flashes())

@pytest.mark.parametrize('status, found', [('disabled', False), ('testing', True)])
def test_disabled_and_testing_providers(client, provider, status, found):
    """ Disabled providers do not exist for users, and testing ones work by their URL """
    set_provider(status=status)
    response = client.get('/login/sso/ucr')
    assert response.status_code == (302 if found else 404)
    provider.claims = claims()
    assert client.get('/login/sso/ucr/callback').status_code == (302 if found else 404)
    assert (logged_username(client) is not None) == found

def test_next_page_of_another_site(client, provider):
    """ The next page after the login is checked before and after the provider """
    response = sso_login(client, provider, claims(), 'https://evil.com')
    assert response.headers['Location'] == '/'
