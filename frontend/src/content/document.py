""" Converts the files that course authors write, problem statements and pages, to the HTML of a
page of the site: AsciiDoc with asciidoctor, Markdown, or HTML as it is. The caller sanitizes the
result (sanitize.py) """
import html
import logging
import os
import posixpath
import re
import subprocess
import tempfile

import markdown

from content.material_folder import MaterialFolder
from content.repo_files import FILE_TYPES

# Formats of the files, by extension, in the order in which a folder with a file of each one
# chooses: a folder may have the source in AsciiDoc and the HTML generated from it
FORMATS = ('html', 'adoc', 'md')

# Maximum seconds that asciidoctor may spend converting a file to HTML
ASCIIDOCTOR_TIMEOUT = 30
# Asciidoctor extensions of the frontend, in this folder, which asciidoctor loads (-r) for every
# file: the one that keeps the [mermaid] blocks, which the pages draw. Callers may add others
ASCIIDOCTOR_EXTENSIONS = (os.path.join(os.path.dirname(os.path.abspath(__file__)),
    'mermaid_block.rb'),)

# The heading that starts a content, which is its title, after the tags that open before it,
# e.g. <h1>Formateador de fecha</h1>, or <div><h2>Enunciado</h2> in HTML statements. A heading
# after text, such as a section, is not a title
TITLE_PATTERN = re.compile(r'\s*(?:<[a-z][^>]*>\s*)*(<(h[12])\b[^>]*>(.*?)</\2>)',
    re.IGNORECASE | re.DOTALL)

# Level of the first headings of a content inside its page, where <h1> is the name of the site and
# <h2> is the title of the content (templates/problem.html and templates/page.html)
CONTENT_HEADING_LEVEL = 3

# Opening or closing tag of a heading, e.g. <h4 id="x"> or </h4>. It is applied to sanitized HTML,
# where '<' only starts tags (nh3 escapes it in texts and attribute values)
HEADING_TAG_PATTERN = re.compile(r'<(/?)h([1-6])\b', re.IGNORECASE)

# Scripts of the pages that show HTML of course authors (statements and pages): MathJax, which
# typesets the formulas (stem), after its configuration, and the drawing of the diagrams ([mermaid])
CONTENT_SCRIPTS = (
    '<script src="/js/problem/mathjax-config.js" defer="defer"></script>',
    '<script src="https://cdn.jsdelivr.net/npm/mathjax@4/tex-chtml.js" defer="defer"></script>',
    '<script src="/js/problem/diagrams.js" type="module" async="async"></script>',
)

logger = logging.getLogger(__name__)

def convert_file(folder: MaterialFolder, name: str, max_size: int, max_folder_size: int,
        extensions: tuple = ()) -> str | None:
    """ Return the HTML of the file of the given name of the folder, by its extension (FORMATS),
    not sanitized, or None if its format is not one of them or asciidoctor cannot convert it
    (convert_asciidoc()). A file that cannot be loaded (MaterialFolder.loadable()) is empty. The
    folder is extracted for asciidoctor up to max_folder_size bytes, files of up to max_size
    each. AsciiDoc is converted with the given paths of Asciidoctor extensions too. Raise
    GitError if git fails """
    extension = posixpath.splitext(name)[1][1:]
    if extension == 'html':
        return folder.read_text(name, max_size)
    if extension == 'md':
        return markdown.markdown(folder.read_text(name, max_size))
    if extension == 'adoc':
        return convert_asciidoc(folder, name, max_size, max_folder_size, extensions)
    return None

def convert_asciidoc(folder: MaterialFolder, name: str, max_size: int, max_folder_size: int,
        extensions: tuple = ()) -> str | None:
    """ Convert the AsciiDoc file of the given name of the folder to embeddable HTML with
    ASCIIDOCTOR_EXTENSIONS and the given ones, or return None if Asciidoctor cannot convert it
    (e.g. it is not UTF-8, or it takes too long); the error goes to the log, because it has paths
    of the server. Raise GitError if git fails """
    # Asciidoctor reads the file and the files that it includes (e.g.
    # include::tests/input000.txt[]) from the disk, so the files of the folder are written to a
    # temporary folder, bounded, and the file after them, whatever room they took. Images and
    # videos are not written: asciidoctor only writes their URLs. Course repos are untrusted, so
    # the safe mode restricts include:: to that folder, otherwise a file could include any
    # readable file of the server. A timeout prevents a malformed file from blocking the request
    # forever. showtitle keeps the title (= Title), which the embedded output (-e) leaves out, and
    # the extensions (-r) add the blocks of VygOJ, e.g. [mermaid] (mermaid_block.rb)
    material = folder.material
    requires = [argument for path in (*ASCIIDOCTOR_EXTENSIONS, *extensions)
        for argument in ('-r', path)]
    try:
        with tempfile.TemporaryDirectory() as temporary:
            folder.tree.extract(folder.path, temporary, max_size, max_folder_size,
                skipped_extensions=tuple(FILE_TYPES))
            path = os.path.join(temporary, name)
            with open(path, 'wb') as file:
                file.write(folder.tree.read(folder.entry(name)))
            process = subprocess.run(['asciidoctor', '-S', 'safe', '-a', 'showtitle', *requires,
                path, '-e', '-o', '-'], capture_output=True, encoding='utf-8',
                errors='replace', timeout=ASCIIDOCTOR_TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        logger.warning('%s %s: asciidoctor failed on %s: %s', material.type, material.name, name,
            type(error).__name__)
        return None
    if process.returncode != 0:
        logger.warning('%s %s: asciidoctor failed on %s: %s', material.type, material.name, name,
            process.stderr[:1000])
        return None
    return process.stdout

def take_title(content: str) -> tuple:
    """ Return the text of the heading that starts the given HTML (TITLE_PATTERN), and the HTML
    without it, so its page shows the title above the content, and only once. The title is
    empty if the content does not start with a heading """
    match = TITLE_PATTERN.match(content)
    if not match:
        return '', content
    title = html.unescape(re.sub('<[^>]*>', '', match[3])).strip()
    return title, content[:match.start(1)] + content[match.end(1):]

def heading_levels(content: str) -> set:
    """ Return the levels of the headings of the HTML, e.g. {1, 4} for <h1> and <h4> """
    return {int(level) for _, level in HEADING_TAG_PATTERN.findall(content)}

def renumber_headings(content: str, levels: set = None) -> str:
    """ Return the sanitized HTML with its headings renumbered, so they follow the title of the
    content in its page without gaps. Authors may use any levels, e.g. <h1>, <h4>, and <h6>: each
    level used becomes the next one by rank from CONTENT_HEADING_LEVEL, <h3>, <h4>, and <h5>,
    keeping their order. Levels beyond <h6> stay <h6>. The levels used are the ones of the
    content and the given ones, e.g. of all the parts of a page (heading_levels()) """
    levels = sorted(heading_levels(content) | (levels or set()))
    new_levels = {level: min(CONTENT_HEADING_LEVEL + rank, 6)
        for rank, level in enumerate(levels)}
    return HEADING_TAG_PATTERN.sub(
        lambda match: f'<{match[1]}h{new_levels[int(match[2])]}', content)
