""" The short texts in Markdown that the heads of the academic units and the professors write in the
official documents of the courses (outlines/, syllabi/), as the HTML of their pages. They have only
the format of a document: paragraphs, emphasis, lists, and links, without images, tables of their
own, nor styles, and headings become paragraphs, since the document has its own ones """
import functools

import markdown
import nh3

# The tags inside a paragraph, e.g. of a reference, and the ones of several paragraphs
INLINE_TAGS = {'br', 'em', 'strong', 'code', 'sub', 'sup', 'a'}
BLOCK_TAGS = INLINE_TAGS | {'p', 'ul', 'ol', 'li', 'blockquote'}
HEADINGS = tuple(f'h{level}' for level in range(1, 7))
URL_SCHEMES = {'http', 'https', 'mailto'}
# Most texts whose HTML each process remembers. Each text is bounded by its field
CACHE_SIZE = 1024

@functools.lru_cache(CACHE_SIZE)
def rich_html(text: str, is_inline: bool = False) -> str:
    """ Return the sanitized HTML of the text, or only the one inside a paragraph (is_inline) """
    html = markdown.markdown(text)
    for tag in HEADINGS:
        html = html.replace(f'<{tag}>', '<p><strong>').replace(f'</{tag}>', '</strong></p>')
    # Relative links would be of the page of the document, which the author does not know
    return nh3.clean(html, tags=INLINE_TAGS if is_inline else BLOCK_TAGS,
        attributes={ 'a': {'href', 'title'} }, url_schemes=URL_SCHEMES,
        url_relative='deny', link_rel='noopener noreferrer').strip()
