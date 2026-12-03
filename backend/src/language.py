""" The programming languages of the solutions: how the backend compiles, runs, and lints the
solutions in each one (LANGUAGES) """
import dataclasses
import os
import re

# Seconds to compile a source file. The Java compiler runs in a JVM, which starts slower than gcc,
# and alecci starts Python and LLVM, and then links with clang
COMPILE_TIMEOUT = 2 # seconds
JAVA_COMPILE_TIMEOUT = 10 # seconds
ALECCI_COMPILE_TIMEOUT = 5 # seconds

# Compiler options of the sanitizers that a problem may ask for in gcc, g++, and clang. Only these
# tools are accepted, any other word in problem.tools is ignored
COMPILE_TOOLS = {
    'asan': ['-fsanitize=address', '-fmessage-length=80'],
    'tsan': ['-fsanitize=thread', '-fmessage-length=80'],
    'ubsan': ['-fsanitize=undefined', '-fmessage-length=80'],
}
# The alecci compiler enables ThreadSanitizer unless it gets --no-tsan or --use-asan. TSan creates a
# thread of its own, which gdb would count, so it is enabled only when the problem asks for it
ALECCI_TOOLS = {
    'asan': ['--use-asan'],
    'tsan': [],
}
# Status lines that alecci writes on every compilation. Without them, a successful compilation has
# no output, as with the other compilers, and the frontend does not show an empty diagnostic
# TODO(jhc): remove when alecci has a quiet mode (citic/alecci#2)
ALECCI_STATUS = re.compile(r'^(?:Compiling with [\w ]+ support|'
        r'Compilation successful! Executable created: \S+)(?:\n|$)', re.MULTILINE)
# Run prefixes of the tools that a problem may ask for. Only these tools are accepted
RUN_TOOLS = {
    'memcheck': ['valgrind', '-q', '-s', '--sigill-diagnostics=yes', '--leak-check=full'],
    'helgrind': ['valgrind', '-q', '-s', '--sigill-diagnostics=yes', '--tool=helgrind'],
}

# Extensions of the files of a solution that are included, not compiled
HEADER_EXTENSIONS = ('.h', '.hpp')

@dataclasses.dataclass(frozen=True)
class Language:
    """ How the backend compiles, runs, and lints the solutions in a programming language """
    # Default name of the main file of the solution in the working directory, its first file, whose
    # stem the commands below use (e.g. solution in ./solution). A solution may name its main file,
    # and the commands use its stem instead (for_main_file()): a public Java class must be in a
    # file of its name
    source_file: str
    # Compiler command and its options, before the source files. Interpreted languages only check
    # the syntax, so students get their syntax errors as compiler errors
    compiler: str
    # Arguments after the source files. The linker resolves symbols in order, so libraries must
    # follow the source files
    compiler_suffix: str
    # Seconds to compile each source file
    compile_timeout: float
    # File that the compiler must create in the working directory, or '' if it creates none. alecci
    # exits with status 0 even when clang fails to link, so the missing file tells the failure
    compiled_file: str
    # Command that runs the compiled solution, before the arguments of the test case
    run_command: str
    # Filter of cpplint, or '' if the language has no linter
    linting_options: str
    # True if the solution is a native executable, where the sanitizers and valgrind work. They do
    # not apply to programs run by an interpreter or a virtual machine
    native: bool = True
    # True if gdb counts the threads created by the solution. The JVM creates threads of its own
    count_threads: bool = True
    # Compiler options of each sanitizer that the problem may ask for (COMPILE_TOOLS)
    compile_tools: dict = dataclasses.field(default_factory=lambda: COMPILE_TOOLS)
    # Compiler options when the problem asks for none of compile_tools, e.g. to disable a sanitizer
    # that the compiler enables by default
    no_tools_options: str = ''
    # Lines that the compiler writes even when it succeeds, removed from its output, or None
    status_lines: re.Pattern = None

    def for_main_file(self, main_file:str) -> 'Language':
        """ Return this language with the stem of the main file of a solution in the place of the
            default one in its commands, e.g. python3 tree.py. vyg.solution_files_error() checked
            the name """
        old, new = (os.path.splitext(name)[0] for name in (self.source_file, main_file))
        return dataclasses.replace(self, **{field: getattr(self, field).replace(old, new)
            for field in ('compiler_suffix', 'compiled_file', 'run_command')})

    def supported_tools(self, tools:list) -> list:
        """ Return the tools that the solutions in this language may use: the sanitizers and
            valgrind only work on native executables """
        return [tool for tool in tools
            if self.native or tool not in COMPILE_TOOLS and tool not in RUN_TOOLS]

    @staticmethod
    def sources(file_names:list) -> list:
        """ Return the names of the files of a solution that are compiled: all but the headers """
        return [name for name in file_names if not name.endswith(HEADER_EXTENSIONS)]

    def compile_command(self, file_names:list, tools:list) -> list:
        """ Return the command that compiles the files of a solution with the options of the tools
            that the problem asks for. Options are defined by the backend, never by users. The
            names of the files were checked: they never start with - nor have spaces """
        command = self.compiler.split()
        # TODO(jhc): override default compiler options with problem.compilerOptionsFor[lang]
        # Tools that the compiler does not support are ignored, e.g. ubsan in alecci
        asked = [tool for tool in tools if tool in self.compile_tools]
        for tool in asked:
            command += self.compile_tools[tool]
        if not asked:
            command += self.no_tools_options.split()
        return command + Language.sources(file_names) + self.compiler_suffix.split()

    def run_argv(self, args:list, tools:list = ()) -> list:
        """ Return the command that runs the compiled solution with the arguments of a test case,
            after the prefix of the first tool of RUN_TOOLS in tools, e.g. valgrind """
        prefix = next((RUN_TOOLS[tool] for tool in tools if tool in RUN_TOOLS), [])
        return [*prefix, *self.run_command.split(), *args]

COMMON_LINT = '-build/header_guard,-build/include_subdir,-runtime/int'
# TODO(jhc): -fno-diagnostics-color
LANGUAGES = {
    'C': Language('solution.c',
        'gcc -g -Wall -Wextra -std=gnu17 -pthread', '-o solution -lm', COMPILE_TIMEOUT,
        'solution', './solution', f'{COMMON_LINT},-readability/casting'),
    'C++': Language('solution.cpp',
        'g++ -g -Wall -Wextra -std=gnu++20 -pthread', '-o solution -lm', COMPILE_TIMEOUT,
        'solution', './solution', f'{COMMON_LINT},-build/c++11,-runtime/references'),
    # The main class of the solution must be the public class Solution (the default code of the
    # frontend). -ea enables assertions, as they are in C without NDEBUG
    # TODO(jhc): lint Java solutions with checkstyle, and count their threads
    'Java': Language('Solution.java',
        'javac -g -encoding UTF-8 -Xlint:all -d .', '', JAVA_COMPILE_TIMEOUT, 'Solution.class',
        'java -ea -cp . Solution', '', native=False, count_threads=False),
    # py_compile reports syntax errors before running the test cases. -I keeps the files of the
    # solution out of sys.path, so a file named py_compile.py cannot replace the check. Python
    # compiles the main file again when it runs it, so the warnings of the compiler (e.g. an invalid
    # escape sequence), which py_compile already reported, are ignored: on the standard error they
    # would make a runtime error. The threads of Python are threads of the operating system, so gdb
    # counts them on the interpreter
    # TODO(jhc): lint Python solutions, e.g. with pylint or pycodestyle
    'Python': Language('solution.py',
        'python3 -I -m py_compile', '', COMPILE_TIMEOUT, '',
        'python3 -W ignore::SyntaxWarning solution.py', '', native=False),
    # alecci translates the solution to LLVM IR and links it with clang into a native executable
    'Alecci': Language('solution.ale',
        'alecci', '-o solution', ALECCI_COMPILE_TIMEOUT, 'solution', './solution', '',
        compile_tools=ALECCI_TOOLS, no_tools_options='--no-tsan', status_lines=ALECCI_STATUS),
}
