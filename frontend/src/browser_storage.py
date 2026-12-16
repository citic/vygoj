""" The data that the pages of a logged user keep in the browser (localStorage), which another user
of the same browser, e.g. in a computer lab, must never get: the owner of that data, which the
pages check before they read it (static/js/storage-owner.js), and the key of the drafts of the
solutions of problems, which keeps them encrypted (static/js/problem/drafts.js). Both are derived
from the username of the user and SECRET_KEY, so only the server makes them, and the browser never
keeps the username (see "Data in the browser" in design/readme.adoc) """
import base64
import hashlib
import hmac

from flask import current_app as app

# Labels of the values derived from SECRET_KEY, so each one is independent of the others: neither
# label is the start of the other
OWNER_LABEL = b'vygoj storage owner\0'
DRAFT_KEY_LABEL = b'vygoj draft key\0'
# Hexadecimal digits of the owner: 128 bits, so two users never get the same one by chance
OWNER_LENGTH = 32

def derive(label: bytes, username: str) -> bytes:
    """ Return the 32 bytes of the HMAC-SHA256 of the username under SECRET_KEY for the use of the
    label """
    secret = app.config['SECRET_KEY'].encode()
    return hmac.new(secret, label + username.encode(), hashlib.sha256).digest()

def storage_owner(username: str) -> str:
    """ Return the owner of the data of the user in the browser, in hexadecimal, which tells
    whether the data there is theirs, but not whose it is """
    return derive(OWNER_LABEL, username).hex()[:OWNER_LENGTH]

def draft_key(username: str) -> str:
    """ Return the AES-256 key of the drafts of the user in the browser, in base64. Only the
    problem page gets it, and only in the session of the user """
    return base64.b64encode(derive(DRAFT_KEY_LABEL, username)).decode()
