""" The URLs of the images, videos, and audio of problem statements and pages: files of their
folder, or of the media servers that the administrator allows in the MEDIA_HOSTS setting, e.g. the
ones of the institution. Contents name the files of a media server by their whole address, or by a
path relative to the media_url of their course and sections. Browsers get those files from it, never
through this site """
import re
import urllib.parse

from repos.git_repo import GitError
from repos.git_tree import normal_path
from settings import SettingsError

# A host of MEDIA_HOSTS: a name with a dot at least, e.g. media.example.edu, or all the names under
# one of them, e.g. *.example.edu. An address (its last part has no letters), a port, or a wildcard
# in other places are not valid, nor a character that would add other sources to the CSP
HOST_PATTERN = re.compile(r'(\*\.)?([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]([a-z0-9-]*[a-z0-9])?',
    re.IGNORECASE)
# The host of a URL of a media server. Only https, without user nor port, and only with the
# characters of names, so browsers never read another host in the same URL, as in
# https://evil.com\@media.example.edu/
MEDIA_URL_PATTERN = re.compile(r'https://([a-z0-9.-]+)(?=[/?#]|\Z)', re.IGNORECASE)
# Most characters of a media_url, joined to the ones that contain it. It is added to each relative
# URL of a content, so a long one would multiply the size of its HTML
MAX_MEDIA_URL_LENGTH = 255
# Characters that a media_url may not have: the ones of control, the backslash, which browsers read
# as a slash, and the ones that end the path of a URL
MEDIA_URL_FORBIDDEN = re.compile(r'[\x00-\x1f\x7f\\?#]')
# Tags that show the files of a media server. The subtitles of videos (<track>) are not among
# them: browsers get the ones of other sites only with CORS, which few media servers send
MEDIA_TAGS = {'audio', 'img', 'source', 'video'}
# Tags whose files are of the folder of the content, and the attributes with their URLs
FILE_TAGS = MEDIA_TAGS | {'track'}
FILE_ATTRIBUTES = {'poster', 'src'}
# Most URLs that the warning of the professor shows, and characters of each one: a file may have
# thousands of them
MAX_SHOWN_URLS = 5
MAX_SHOWN_LENGTH = 200

def check_config(config: dict):
    """ Raise SettingsError if MEDIA_HOSTS in config.py is not a list of names of hosts """
    hosts = config['MEDIA_HOSTS']
    if not isinstance(hosts, list) or not all(
            isinstance(host, str) and HOST_PATTERN.fullmatch(host) for host in hosts):
        raise SettingsError('MEDIA_HOSTS in config.py must be a list of names of hosts, without '
            'https:// nor port, e.g. ["media.example.edu"], or ["*.example.edu"] for all the '
            'hosts of a domain')

def csp_sources(hosts: list) -> list:
    """ Return the sources of the CSP for the hosts of MEDIA_HOSTS, only over https. The CSP reads
    their wildcards as is_allowed(): all the names under the domain, but not the domain itself """
    return [f'https://{host}' for host in hosts]

def join_media_url(base: str, value) -> str:
    """ Return the address of the folder of the media_url of an entry of the catalog, with a final
    slash: an https address stays as it is, and a relative one is joined to base, the address of
    the material that contains the entry, or '' without it, which gives ''. The value is unchecked.
    Raise ValueError if it is not valid. Its host is not checked here, but in each file """
    if (not isinstance(value, str) or not value or value != value.strip()
            or MEDIA_URL_FORBIDDEN.search(value)):
        raise ValueError(value)
    folder = f'{value.rstrip("/")}/'
    if is_absolute(value):
        if not MEDIA_URL_PATTERN.match(value):
            raise ValueError(value)
        url = folder
    else:
        url = urllib.parse.urljoin(base, folder) if base else ''
    if len(url) > MAX_MEDIA_URL_LENGTH:
        raise ValueError(value)
    return url

class MediaUrls:
    """ Checks the URLs of the images, videos, and audio of a content, finds the relative ones in
    its folder or in its media server, and keeps the ones that it removes, for the warning of its
    professor """

    def __init__(self, hosts: list = (), media_url: str = '', folder=None):
        """ The files of other sites may only be of the given hosts, the ones of MEDIA_HOSTS.
        media_url is the address of the media server of the content (Material.get_media_url()), if
        any, and folder has the files of the content (a MaterialFolder), None if it is not in the
        repo """
        self.hosts = [host.lower() for host in hosts]
        self.media_url = media_url
        self.folder = folder
        # The error of git that did not let find a file. nh3 ignores the exceptions of the function
        # that checks the attributes, so sanitize_html() raises it later
        self.error = None
        # The removed URLs, once each, in the order of the content (the keys of a dict)
        self.removed = {}

    def check(self, tag: str, attribute: str, value: str) -> str | None:
        """ Return the value of the attribute of the tag, or None to remove it if it is the URL of
        a file of a site that is not allowed. The path of a file that the folder does not have is
        joined to the address of the media server of the content, if it has one. The other
        attributes are kept """
        if tag not in FILE_TAGS or attribute not in FILE_ATTRIBUTES:
            return value
        url = value.strip()
        if tag in MEDIA_TAGS and self.media_url and is_path(url) and not self.in_folder(url):
            url = value = urllib.parse.urljoin(self.media_url, url)
        if not is_absolute(url) or (tag in MEDIA_TAGS and self.is_allowed(url)):
            return value
        self.removed[url[:MAX_SHOWN_LENGTH]] = True
        return None

    def in_folder(self, url: str) -> bool:
        """ Whether the relative URL is of a file of the folder of the content, which the files
        route serves. An error of git is kept in error, and the URL stays as it is """
        path = normal_path(urllib.parse.unquote(urllib.parse.urlsplit(url).path))
        if self.folder is None or not path:
            return False
        try:
            entry = self.folder.entry(path)
        except GitError as error:
            self.error = error
            return True
        return entry is not None and entry.kind == 'file'

    def is_allowed(self, url: str) -> bool:
        """ Whether the absolute URL is of a media server of MEDIA_HOSTS """
        match = MEDIA_URL_PATTERN.match(url)
        return match is not None and any(
            fits_host(match[1].lower(), host) for host in self.hosts)

    def warnings(self) -> list:
        """ Return the warnings for the professor, as (code, parameters): one with the first
        removed URLs, or none """
        if not self.removed:
            return []
        params = {'urls': ', '.join(list(self.removed)[:MAX_SHOWN_URLS])}
        if not self.hosts:
            return [('external_media', params)]
        return [('media_not_allowed', {**params, 'hosts': ', '.join(self.hosts)})]

def is_absolute(url: str) -> bool:
    """ Whether the URL may be of another site: it has a scheme, or it starts with //. A URL that
    cannot be parsed counts as one, so it is not kept """
    try:
        return url.startswith('//') or bool(urllib.parse.urlsplit(url).scheme)
    except ValueError:
        return True

def is_path(url: str) -> bool:
    """ Whether the URL is a path relative to the folder of the content, e.g. img/a.png, not an
    absolute path of this site (/img/logo.svg) nor of another one """
    return bool(url) and not url.startswith(('/', '#', '?')) and not is_absolute(url)

def fits_host(name: str, host: str) -> bool:
    """ Whether the name of a host is the given one of MEDIA_HOSTS, or is under its domain if it
    has a wildcard: a.example.edu and a.b.example.edu fit *.example.edu, but example.edu does
    not. Both are in lower case """
    if host.startswith('*.'):
        return name.endswith(host[1:]) and len(name) > len(host[1:])
    return name == host
