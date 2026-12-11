""" Converts the files that course authors write, problem statements and pages, to the HTML of a
page of the site: AsciiDoc with asciidoctor, Markdown, or HTML as it is. The caller sanitizes the
result (sanitize.py) """
import functools
import hashlib
import html
import logging
import os
import posixpath
import re
import subprocess
import tempfile
import time

import markdown

from content.material_folder import MaterialFolder
from content.repo_files import FILE_TYPES
from repos.git_repo import run_bounded

# Formats of the files, by extension, in the order in which a folder with a file of each one
# chooses: a folder may have the source in AsciiDoc and the HTML generated from it
FORMATS = ('html', 'adoc', 'md')

# Maximum seconds that asciidoctor may spend converting a file to HTML
ASCIIDOCTOR_TIMEOUT = 30
# Options of asciidoctor for every file. Course repos are untrusted, so the safe mode restricts
# include:: to the folder of the file, otherwise a file could include any readable file of the
# server. showtitle keeps the title (= Title), which the embedded output (-e) leaves out
ASCIIDOCTOR_OPTIONS = ('-S', 'safe', '-a', 'showtitle', '-e')
# Asciidoctor extensions of the frontend, in this folder, which asciidoctor loads (-r) for every
# file: the one that keeps the [mermaid] blocks, which the pages draw. Callers may add others
ASCIIDOCTOR_EXTENSIONS = (os.path.join(os.path.dirname(os.path.abspath(__file__)),
    'mermaid_block.rb'),)
# Bytes of the errors and warnings that asciidoctor may write while it converts several files;
# beyond them, it is stopped
MAX_ASCIIDOCTOR_ERRORS = 1024 * 1024
# Folder of the root of the files that asciidoctor converts together where it writes their HTML.
# The root holds folders named after numbers (write_folder()), so it is not one of them
HTML_FOLDER = '.html'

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

class ConversionError(Exception):
    """ Asciidoctor could not convert a file: it rejected it (rejected), e.g. it is not UTF-8 or
    its HTML is too large, and would reject it again, or it could not run, e.g. it took too
    long """

    def __init__(self, rejected: bool):
        super().__init__('asciidoctor rejected the file' if rejected else 'asciidoctor failed')
        self.rejected = rejected

def convert_file(folder: MaterialFolder, name: str, max_size: int,
        max_folder_size: int) -> str | None:
    """ Return the HTML of the file of the given name of the folder, by its extension (FORMATS),
    not sanitized, or None if its format is not one of them or asciidoctor cannot convert it
    (convert_asciidoc()). A file that cannot be loaded (MaterialFolder.loadable()) is empty. The
    folder is extracted for asciidoctor up to max_folder_size bytes, files of up to max_size
    each. Raise GitError if git fails """
    extension = posixpath.splitext(name)[1][1:]
    if extension == 'html':
        return folder.read_text(name, max_size)
    if extension == 'md':
        return markdown.markdown(folder.read_text(name, max_size))
    if extension == 'adoc':
        try:
            return convert_asciidoc(folder, name, max_size, max_folder_size)
        except ConversionError:
            return None
    return None

def convert_asciidoc(folder: MaterialFolder, name: str, max_size: int, max_folder_size: int,
        extensions: tuple = ()) -> str:
    """ Return the AsciiDoc file of the given name of the folder converted to embeddable HTML of
    up to max_folder_size bytes, with ASCIIDOCTOR_EXTENSIONS and the given ones. Raise
    ConversionError if asciidoctor cannot convert it, e.g. it is not UTF-8, or it takes too long;
    the error goes to the log, because it has paths of the server. Raise GitError if git fails """
    material = folder.material
    # A timeout prevents a malformed file from blocking the request forever
    try:
        with tempfile.TemporaryDirectory() as temporary:
            write_folder(folder, [name], temporary, max_size, max_folder_size)
            process = run_bounded([*asciidoctor_command(extensions),
                os.path.join(temporary, name), '-o', '-'], None, ASCIIDOCTOR_TIMEOUT,
                max_folder_size)
    except (OSError, subprocess.SubprocessError) as error:
        logger.warning('%s %s: asciidoctor failed on %s: %s', material.type, material.name, name,
            type(error).__name__)
        raise ConversionError(rejected=False) from error
    if process is None:
        logger.warning('%s %s: the HTML or the errors of %s are larger than %d bytes',
            material.type, material.name, name, max_folder_size)
        raise ConversionError(rejected=True)
    if process.returncode != 0:
        logger.warning('%s %s: asciidoctor failed on %s: %s', material.type, material.name, name,
            process.stderr[:1000].decode(errors='replace'))
        raise ConversionError(rejected=True)
    return process.stdout.decode(errors='replace')

def convert_asciidoc_files(root: str, paths: list, deadline: float, extensions: tuple = ()):
    """ Convert the AsciiDoc files of the given paths, relative to the root folder of the disk
    (e.g. written by write_folder()), in one process of asciidoctor for all of them, which takes
    far less time than a process for each one (Ruby takes about 0.3 s to start), with
    ASCIIDOCTOR_EXTENSIONS and the given ones. Yield (path, html_file) for each one converted, in
    their order: the path of the file with its HTML, or None if asciidoctor rejected it. Files
    that are not converted before the deadline (of time.monotonic()) are left out. Errors go to
    the log """
    # Asciidoctor writes the HTML of each file in HTML_FOLDER of the root, with the folders of the
    # file, and stops at the first file that it rejects, so the files after it are converted by
    # another process. In the safe mode, it writes only inside its working folder, and each file
    # includes only files of its own folder, as when it is converted alone
    # The working folder of asciidoctor is its real path, e.g. /private/var/... for /var/... in
    # macOS, so the output folder is inside it for Ruby too
    root = os.path.realpath(root)
    output = os.path.join(root, HTML_FOLDER)
    pending = list(paths)
    while pending and deadline > time.monotonic():
        process = run_asciidoctor([*asciidoctor_command(extensions), '-R', root, '-D', output,
            *(os.path.join(root, path) for path in pending)], root, deadline)
        converted = len(pending)
        for index, path in enumerate(pending):
            if not os.path.isfile(html_path(output, path)):
                converted = index
                break
        # A process that was stopped may have been writing the HTML of the last file
        if process is None:
            converted = max(converted - 1, 0)
        for path in pending[:converted]:
            yield path, html_path(output, path)
        if process is None:
            return
        if converted < len(pending):
            logger.warning('asciidoctor rejected %s: %s', pending[converted],
                process.stderr[:1000].decode(errors='replace'))
            yield pending[converted], None
            converted += 1
        pending = pending[converted:]

def run_asciidoctor(arguments: list, cwd: str,
        deadline: float) -> subprocess.CompletedProcess | None:
    """ Return the process of asciidoctor with the given arguments and working folder (cwd) that
    ended before the deadline (of time.monotonic()), or None if it was stopped: it took too long
    or wrote too many errors, or it could not start. Errors go to the log """
    try:
        process = run_bounded(arguments, None, max(deadline - time.monotonic(), 0),
            MAX_ASCIIDOCTOR_ERRORS, cwd)
    except (OSError, subprocess.SubprocessError) as error:
        logger.warning('asciidoctor failed: %s', type(error).__name__)
        return None
    if process is None:
        logger.warning('asciidoctor wrote more than %d bytes of errors', MAX_ASCIIDOCTOR_ERRORS)
    return process

def html_path(output: str, path: str) -> str:
    """ Return the path where asciidoctor writes the HTML of the AsciiDoc file of the given path,
    relative to its root folder, in the given output folder """
    return os.path.join(output, *posixpath.splitext(path)[0].split('/')) + '.html'

def read_html(path: str, max_size: int) -> str | None:
    """ Return the HTML of the file, or None if it is larger than max_size bytes """
    with open(path, 'rb') as file:
        content = file.read(max_size + 1)
    if len(content) > max_size:
        logger.warning('the HTML of %s is larger than %d bytes', path, max_size)
        return None
    return content.decode(errors='replace')

def write_folder(folder: MaterialFolder, names: list, target: str, max_size: int,
        max_folder_size: int) -> int:
    """ Write the files of the folder into the target folder of the disk for asciidoctor, which
    reads the files that an AsciiDoc file includes (e.g. include::tests/input000.txt[]) from the
    disk: up to max_folder_size bytes, files of up to max_size each, and the files of the given
    names (in the folder) after them, whatever room they took. Images and videos are not written:
    asciidoctor only writes their URLs. Return the bytes written. Raise GitError if git fails, or
    OSError if a file cannot be written """
    os.makedirs(target, exist_ok=True)
    size = folder.tree.extract(folder.path, target, max_size, max_folder_size,
        skipped_extensions=tuple(FILE_TYPES))
    for name in names:
        content = folder.tree.read(folder.entry(name))
        with open(os.path.join(target, name), 'wb') as file:
            file.write(content)
        size += len(content)
    return size

def asciidoctor_command(extensions: tuple = ()) -> list:
    """ Return the command of asciidoctor with ASCIIDOCTOR_OPTIONS, and ASCIIDOCTOR_EXTENSIONS and
    the given ones, which add the blocks of VygOJ, e.g. [mermaid] (mermaid_block.rb) """
    return ['asciidoctor', *ASCIIDOCTOR_OPTIONS, *(argument
        for path in (*ASCIIDOCTOR_EXTENSIONS, *extensions) for argument in ('-r', path))]

@functools.cache
def converter_hash(extensions: tuple = ()) -> str:
    """ Return the hash of the conversion of AsciiDoc with the given extensions: of
    ASCIIDOCTOR_OPTIONS and of the code of the extensions, which change the HTML. It is read once
    per process. The version of asciidoctor is left out: a new one changes little, and checking
    it would start Ruby """
    digest = hashlib.sha256('\0'.join(ASCIIDOCTOR_OPTIONS).encode())
    for path in (*ASCIIDOCTOR_EXTENSIONS, *extensions):
        with open(path, 'rb') as file:
            digest.update(hashlib.sha256(file.read()).digest())
    return digest.hexdigest()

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
