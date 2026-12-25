""" Sanitizes the HTML written by course authors: problem statements, and the pages of courses with
their questions. Course repositories are untrusted, and their HTML is shown inside the pages of the
site. Sanitizing keeps the formatting that Asciidoctor, Markdown, and hand-written HTML produce,
and the images, videos, and audio of the content folder and of the allowed media servers
(content/media_urls.py), and removes everything that could run code in the site, change the page, or
send data to other sites (scripts, event handlers, forms, javascript: URLs) """
import urllib.parse

import nh3

from content.media_urls import MediaUrls

# Prefix added to every id of the content, so its ids cannot collide with the ids of the page
# that JavaScript looks for, such as 'language' or 'run_button' (DOM clobbering). Asciidoctor
# ids are like '_section_title', and they become 'content__section_title'
ID_PREFIX = 'content_'

# The default tags of nh3 (formatting, lists, tables, images, links...), some old ones that
# hand-written statements use, and the ones of videos and audio. Tags not listed are removed, but
# their text is kept
TAGS = nh3.ALLOWED_TAGS | {'address', 'audio', 'font', 'source', 'track', 'video'}

# Tags removed with all their contents, because their text is not meant to be shown (e.g. the
# <title> of a statement written as a whole HTML document), or it is code (scripts and styles,
# which could change the whole page). Frames are not supported, so videos of video sites (e.g.
# video::id[youtube]) are removed. Inline SVG and MathML are not supported either; SVG images can
# be shown with <img>
CLEAN_CONTENT_TAGS = {'head', 'iframe', 'math', 'noscript', 'script', 'style', 'svg', 'template',
    'textarea', 'title'}

# Attributes allowed for each tag, '*' for all tags. Event handler attributes (onclick...) are
# never allowed. The URLs of images, videos, and audio are also checked by MediaUrls
ATTRIBUTES = {tag: set(names) for tag, names in nh3.ALLOWED_ATTRIBUTES.items()}
ATTRIBUTES['*'] = {'class', 'id', 'style', 'title'}
ATTRIBUTES['audio'] = {'loop', 'muted', 'src'}
# Asciidoctor marks the language of source code blocks, e.g. <code data-lang="cpp">
ATTRIBUTES['code'] = {'data-lang'}
ATTRIBUTES['font'] = {'color'}
ATTRIBUTES['li'] = {'value'}
ATTRIBUTES['ol'] = ATTRIBUTES.get('ol', set()) | {'reversed', 'type'}
ATTRIBUTES['source'] = {'src', 'type'}
ATTRIBUTES['table'] = ATTRIBUTES.get('table', set()) | {'border', 'cellpadding', 'cellspacing'}
# Subtitles of videos
ATTRIBUTES['track'] = {'default', 'kind', 'label', 'src', 'srclang'}
ATTRIBUTES['video'] = {'height', 'loop', 'muted', 'playsinline', 'poster', 'src', 'width'}

# Attributes that the sanitizer sets, replacing the ones of the author. Videos and audio always
# show their controls, and do not download the whole file before playing. Autoplay is not allowed
SET_ATTRIBUTES = {tag: {'controls': '', 'preload': 'metadata'} for tag in ('audio', 'video')}

# CSS properties allowed in style attributes. Others, such as position, could place the content
# over the controls of the page to deceive students
STYLE_PROPERTIES = {'background-color', 'border', 'color', 'font-family', 'font-size',
    'font-style', 'font-weight', 'height', 'line-height', 'margin', 'padding', 'text-align',
    'vertical-align', 'width'}

# Absolute URLs may only use these schemes, so javascript: and data: URLs are removed
URL_SCHEMES = {'http', 'https', 'mailto'}

def sanitize_html(html: str, files_url: str, media: MediaUrls, commit: str = '') -> str:
    """ Return the given HTML sanitized. files_url is the URL where the files of the content are
    served, e.g. '/problem/CI0112/hello/files/', to rewrite the relative URLs of the content, and
    commit is the version of its course, which the URLs of its files carry. media checks the URLs
    of its images, videos, and audio, and keeps the ones that it removes. nh3 checks them before
    rewriting the relative ones. Raise GitError if git fails to find a file of the content """
    if not html:
        return ''
    clean = nh3.clean(html, tags=TAGS, clean_content_tags=CLEAN_CONTENT_TAGS,
        attributes=ATTRIBUTES, set_tag_attribute_values=SET_ATTRIBUTES,
        attribute_filter=media.check, filter_style_properties=STYLE_PROPERTIES,
        url_schemes=URL_SCHEMES, id_prefix=ID_PREFIX,
        url_relative=lambda url: rewrite_relative_url(url, files_url, commit))
    if media.error:
        raise media.error
    return clean

def rewrite_relative_url(url: str, files_url: str, commit: str = '') -> str | None:
    """ Return the URL that browsers must use for the given relative URL of the content, or None
    to remove it. Contents refer to files of their folder, e.g. 'img/diagram.svg', but problem
    pages are /problem/<course>/<problem>, where browsers would resolve that URL to
    /problem/<course>/img/diagram.svg. They are served from files_url instead, in the version of
    the commit of the content, if any (file_version() of courses/course_controller.py) """
    # Links to sections of the content point to the prefixed ids
    if url.startswith('#'):
        return f'#{ID_PREFIX}{url[1:]}'
    # URLs such as //host/path go to other sites with the scheme of the page, they are removed
    # because their scheme is not checked
    if url.startswith('//'):
        return None
    # Absolute paths (/course/CI0112) refer to pages of this site, they are kept as they are
    if url.startswith('/'):
        return url
    # Paths relative to the content folder. urljoin resolves ./ and ../ as browsers do. A path
    # that goes out of files_url is just another URL of this site, and the files route only
    # serves images, videos, and audio inside the content folder anyway
    joined = urllib.parse.urljoin(files_url, url)
    return with_commit(joined, commit) if commit and joined.startswith(files_url) else joined

def with_commit(url: str, commit: str) -> str:
    """ Return the URL of a file of the content with the commit of its version in its query, before
    its fragment, if any, e.g. '/problem/CI0112/hello/files/img/a.svg?commit=<commit>#layer' """
    parts = urllib.parse.urlsplit(url)
    query = '&'.join(filter(None, (parts.query, f'commit={commit}')))
    return parts._replace(query=query).geturl()
