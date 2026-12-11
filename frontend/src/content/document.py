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

# Maximum seconds that asciidoctor may spend converting a file to HTML. Ruby ignores the signal
# that ends it while it lacks memory (ASCIIDOCTOR_MAX_MEMORY), so it is killed
ASCIIDOCTOR_TIMEOUT = 30
# Maximum bytes of virtual memory of asciidoctor (ulimit -v), so a file whose attributes or
# include:: repeat a text exponentially, which takes gigabytes in a few seconds, fails at once.
# The largest valid page, a file of MAX_STATEMENT_SIZE that includes MAX_PROBLEM_SIZE, takes
# about 220 MB of memory; with less than 768 MiB of virtual memory, Ruby spins in its garbage
# collector until the timeout. Only Linux applies it: macOS refuses the limit
ASCIIDOCTOR_MAX_MEMORY = 1024 * 1024 * 1024
# Script of sh that runs the command of its arguments after the first one with the virtual memory
# of the first one, in KiB. The limit is set before exec, in the process of asciidoctor, because
# preexec_fn of subprocess is not safe in the threads of gunicorn. A limit that cannot be set is
# ignored: Linux refuses it only beyond the hard limit, which bounds asciidoctor then
MEMORY_LIMIT_SCRIPT = 'ulimit -S -v "$1" 2>/dev/null; shift; exec "$@"'
# What Ruby writes in its errors when its memory runs out
MEMORY_ERROR = b'failed to allocate memory'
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

# Reasons why asciidoctor does not convert a file (ConversionError): it rejects it, e.g. it is not
# UTF-8, it takes more than ASCIIDOCTOR_TIMEOUT seconds or ASCIIDOCTOR_MAX_MEMORY bytes, or its
# HTML is larger than the limit of its caller, which it would do again (REJECTED_REASONS); or it
# could not run, e.g. it is not installed, which may not repeat
INVALID, SLOW, MEMORY, LARGE, FAILED = 'invalid', 'slow', 'memory', 'large', 'failed'
REJECTED_REASONS = (INVALID, SLOW, MEMORY, LARGE)
# Warning for the professor about a file that asciidoctor rejects for its size or its time
# (material_warnings.py), by the reason, and the other reasons take the warning of the caller
REASON_WARNINGS = { SLOW: 'slow_conversion', MEMORY: 'conversion_memory',
    LARGE: 'large_conversion' }

class ConversionError(Exception):
    """ Asciidoctor did not convert a file, for the given reason (REJECTED_REASONS or FAILED) """

    def __init__(self, reason: str):
        super().__init__(f'asciidoctor did not convert the file: {reason}')
        self.reason = reason

    @property
    def rejected(self) -> bool:
        """ True if asciidoctor rejected the file, and would reject it again """
        return self.reason in REJECTED_REASONS

    def warning(self, file: str, failed_code: str, max_html_size: int) -> tuple:
        """ Return the warning about the file for its professor, as the parameters of
        vyg.Material.add_warning(): the one of the reason, or else the given code, e.g. the file
        is not valid AsciiDoc in UTF-8. The HTML of the file was bounded to max_html_size """
        return REASON_WARNINGS.get(self.reason, failed_code), { 'file': file,
            'seconds': ASCIIDOCTOR_TIMEOUT,
            'size': ASCIIDOCTOR_MAX_MEMORY if self.reason == MEMORY else max_html_size }

def convert_file(folder: MaterialFolder, name: str, max_size: int,
        max_folder_size: int) -> str | None:
    """ Return the HTML of the file of the given name of the folder, by its extension (FORMATS),
    not sanitized, or None if its format is not one of them. A file that cannot be loaded
    (MaterialFolder.loadable()) is empty. The folder is extracted for asciidoctor up to
    max_folder_size bytes, files of up to max_size each. Raise ConversionError if asciidoctor
    does not convert it (convert_asciidoc()), or GitError if git fails """
    extension = posixpath.splitext(name)[1][1:]
    if extension == 'html':
        return folder.read_text(name, max_size)
    if extension == 'md':
        return markdown.markdown(folder.read_text(name, max_size))
    if extension == 'adoc':
        return convert_asciidoc(folder, name, max_size, max_folder_size)
    return None

def convert_asciidoc(folder: MaterialFolder, name: str, max_size: int, max_folder_size: int,
        extensions: tuple = ()) -> str:
    """ Return the AsciiDoc file of the given name of the folder converted to embeddable HTML of
    up to max_folder_size bytes, with ASCIIDOCTOR_EXTENSIONS and the given ones. Raise
    ConversionError if asciidoctor does not convert it, e.g. it is not UTF-8, or it takes too
    long; the error goes to the log, because it has paths of the server. The files written for
    asciidoctor are always removed. Raise GitError if git fails """
    material = folder.material
    def log(problem: str):
        logger.warning('%s %s: asciidoctor did not convert %s: %s', material.type, material.name,
            name, problem)
    try:
        with tempfile.TemporaryDirectory() as temporary:
            write_folder(folder, [name], temporary, max_size, max_folder_size)
            process = run_bounded([*asciidoctor_command(extensions),
                os.path.join(temporary, name), '-o', '-'], None, ASCIIDOCTOR_TIMEOUT,
                max_folder_size)
    except subprocess.TimeoutExpired as error:
        log(f'it took more than {ASCIIDOCTOR_TIMEOUT} s')
        raise ConversionError(SLOW) from error
    except (OSError, subprocess.SubprocessError) as error:
        log(type(error).__name__)
        raise ConversionError(FAILED) from error
    if process is None:
        log(f'its HTML or its errors are larger than {max_folder_size} bytes')
        raise ConversionError(LARGE)
    if process.returncode != 0:
        log(process.stderr[:1000].decode(errors='replace'))
        raise ConversionError(failure_reason(process))
    return process.stdout.decode(errors='replace')

def failure_reason(process: subprocess.CompletedProcess) -> str:
    """ Return why the process of asciidoctor failed: its memory ran out (MEMORY), or it rejected
    the file (INVALID). Ruby writes the error last """
    return MEMORY if MEMORY_ERROR in process.stderr[-200:] else INVALID

def convert_asciidoc_files(root: str, paths: list, deadline: float, extensions: tuple = ()):
    """ Convert the AsciiDoc files of the given paths, relative to the root folder of the disk
    (e.g. written by write_folder()), in one process of asciidoctor for all of them, which takes
    far less time than a process for each one (Ruby takes about 0.3 s to start), with
    ASCIIDOCTOR_EXTENSIONS and the given ones. Yield (path, html_file, reason) for each one, in
    their order: the path of the file with its HTML and None, or None and the reason why
    asciidoctor rejected it (REJECTED_REASONS). Files that are not converted before the deadline
    (of time.monotonic()) are left out. Errors go to the log """
    # Asciidoctor writes the HTML of each file in HTML_FOLDER of the root, with the folders of the
    # file, and stops at the first file that it rejects, so the files after it are converted by
    # another process. In the safe mode, it writes only inside its working folder, and each file
    # includes only files of its own folder, as when it is converted alone
    # The working folder of asciidoctor is its real path, e.g. /private/var/... for /var/... in
    # macOS, so the output folder is inside it for Ruby too
    root = os.path.realpath(root)
    output = os.path.join(root, HTML_FOLDER)
    pending = list(paths)
    while pending:
        # Each process gets the time of a file, so a file is too slow only when it takes that
        # time alone, as the first one of its process
        timeout = min(ASCIIDOCTOR_TIMEOUT, deadline - time.monotonic())
        if timeout <= 0:
            return
        process, stop_reason = run_asciidoctor([*asciidoctor_command(extensions), '-R', root,
            '-D', output, *(os.path.join(root, path) for path in pending)], root, timeout)
        if stop_reason == FAILED:
            return
        converted = converted_count(output, pending)
        if process is None and converted:
            # The process that was stopped may have been writing the HTML of the last file,
            # which is left for the workers, and another process goes on with the files after it
            yield from ((path, html_path(output, path), None) for path in pending[:converted - 1])
            pending = pending[converted:]
            continue
        if process is None and stop_reason == SLOW and timeout < ASCIIDOCTOR_TIMEOUT:
            return
        yield from ((path, html_path(output, path), None) for path in pending[:converted])
        if converted < len(pending):
            reason = stop_reason or failure_reason(process)
            logger.warning('asciidoctor rejected %s: %s', pending[converted],
                reason if process is None else process.stderr[:1000].decode(errors='replace'))
            yield pending[converted], None, reason
            converted += 1
        pending = pending[converted:]

def run_asciidoctor(arguments: list, cwd: str, timeout: float) -> tuple:
    """ Run asciidoctor with the given arguments and working folder (cwd) for up to the given
    seconds. Return the process and None if it ended, or None and why it was stopped: it took the
    whole time (SLOW), it wrote more than MAX_ASCIIDOCTOR_ERRORS bytes of errors (INVALID), or it
    could not start (FAILED). Errors go to the log """
    try:
        process = run_bounded(arguments, None, timeout, MAX_ASCIIDOCTOR_ERRORS, cwd)
    except subprocess.TimeoutExpired:
        return None, SLOW
    except (OSError, subprocess.SubprocessError) as error:
        logger.warning('asciidoctor failed: %s', type(error).__name__)
        return None, FAILED
    if process is None:
        logger.warning('asciidoctor wrote more than %d bytes of errors', MAX_ASCIIDOCTOR_ERRORS)
        return None, INVALID
    return process, None

def converted_count(output: str, paths: list) -> int:
    """ Return how many of the given paths, from the first one, asciidoctor converted to the
    output folder """
    for index, path in enumerate(paths):
        if not os.path.isfile(html_path(output, path)):
            return index
    return len(paths)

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
    the given ones, which add the blocks of VygOJ, e.g. [mermaid] (mermaid_block.rb), with up to
    ASCIIDOCTOR_MAX_MEMORY bytes of virtual memory (MEMORY_LIMIT_SCRIPT) """
    return ['sh', '-c', MEMORY_LIMIT_SCRIPT, 'sh', str(ASCIIDOCTOR_MAX_MEMORY // 1024),
        'asciidoctor', *ASCIIDOCTOR_OPTIONS, *(argument
        for path in (*ASCIIDOCTOR_EXTENSIONS, *extensions) for argument in ('-r', path))]

@functools.cache
def converter_hash(extensions: tuple = ()) -> str:
    """ Return the hash of the conversion of AsciiDoc with the given extensions: of
    ASCIIDOCTOR_OPTIONS and of the code of the extensions, which change the HTML, and of the
    limits of asciidoctor, so the files that they rejected are converted again when they grow. It
    is read once per process. The version of asciidoctor is left out: a new one changes little,
    and checking it would start Ruby """
    digest = hashlib.sha256('\0'.join((*ASCIIDOCTOR_OPTIONS, str(ASCIIDOCTOR_TIMEOUT),
        str(ASCIIDOCTOR_MAX_MEMORY))).encode())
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
