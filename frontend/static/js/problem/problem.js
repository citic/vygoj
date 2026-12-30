import * as monaco from 'https://esm.sh/monaco-editor';
import {
  ExecutionResult, MAIN_FILES, Problem, SOLUTION_EXTENSIONS, SOLUTION_FILE_PATTERN, Status,
} from '../vyg.js';
import { CHECK_EVENT, STATUS_EVENT, formatBytes } from '../site.js';
import { showGrade } from '../progress.js';
import { GRADED_EVENT } from '../deadline-count.js';
import { whenClosed } from '../material-dates.js';
import _ from '../i18n.js';
import '../components/monaco-editor.js';
import LanguageClient, { fileUri } from '../components/lang-client.js';
import Drafts from './drafts.js';
import '../components/editor-toolbar.js';
import '../components/tab-control.js';

// Milliseconds to wait for the answers of the server, so the page never waits forever. The time of
// a run depends on the limits of the judge, so the page gets it in data-run-timeout (seconds, see
// Limits.client_run_timeout() in limits.py). DEFAULT_RUN_TIMEOUT is used if it is missing
const FETCH_TIMEOUT = 30000;
const DEFAULT_RUN_TIMEOUT = 120000;
// HTTP statuses of the frontend or a proxy when the judge cannot be reached
const UNREACHABLE_STATUSES = [502, 503, 504];
// Milliseconds that the result of a save stays next to the Save button. Its errors stay until the
// next save
const SAVE_STATUS_TIME = 5000;
// A commit of the student repo, as the server names the versions of a solution
const COMMIT = /^[0-9a-f]{40}$/;
// The parts of a test case of the user that the judge runs and checks. Its description is not
// sent to the judge, and the server bounds it apart
const TEST_PARTS = ['args', 'stdin', 'stdout', 'stderr'];
// Side in pixels of the square of the corner handle of an element with CSS resize, about the size
// that browsers draw it
const RESIZE_HANDLE_SIZE = 16;
// A line of the compiler, the linker, or the linter about a line of a file of the solution, with
// its file, its line, its column or section of the linker, its severity, and its message. E.g.
// "tree.c:4:18: error: 'y' undeclared" (gcc), "/tmp/solution.c:3:(.text+0x5): undefined reference
// to `foo'" (ld), "solution.c:5:  Missing space after ,  [whitespace/comma] [3]" (cpplint),
// "Solution.java:7: error: ';' expected" (javac), or "solution.ale:3:1: syntax error: unexpected
// token 'end'" (alecci). The files of the solution are in /home/student, so lines about other
// folders (e.g. /usr/include/tree.h) are not diagnostics, even if a file of the solution has the
// same name. The linker may name a temporary copy in /tmp
const DIAGNOSTIC = /^(?:\/home\/student\/|\/tmp\/)?([\w-]+\.\w+):(\d+):(?:(\d+):|(\(\.[^)]*\)):)?\s*(?:(?:fatal |syntax )?(error|warning|note):)?\s*(.*)$/;
// A line of Python about a line of a file, e.g. '  File "tree.py", line 3' of a syntax error. Its
// message is in a later line that names the error, e.g. "SyntaxError: invalid syntax"
const PYTHON_DIAGNOSTIC = /^\s*File "(?:\/home\/student\/)?([\w-]+\.py)", line (\d+)/;
const PYTHON_ERROR = /^\w*(?:Error|Exception|Warning)\b/;
// An error of alecci with its line at the end, e.g. "solution.ale: error: undefined variable 'y'
// (line 2)"
const ALECCI_DIAGNOSTIC = /^(?:\/home\/student\/)?([\w-]+\.ale): (error|warning): (.*) \(line (\d+)\)$/;
// Extensions of the files of a solution with an icon in /img/files/<extension>.svg: the file
// icons of Visual Studio Code (vscode-icons, MIT license). Other extensions get file.svg. They are
// files of this site, because the CSP blocks images of other sites (see design/readme.adoc)
const FILE_ICONS = ['c', 'h', 'cpp', 'hpp', 'java', 'py'];

// Returns the extensions of the main file of a solution in the language (the one of its default
// name, e.g. c in solution.c), or of the other files
function fileExtensions(language, main) {
  return main ? [MAIN_FILES[language]?.split('.').pop()] : SOLUTION_EXTENSIONS[language] ?? [];
}

// True if the point is in the rectangle
function isOver(rect, x, y) {
  return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
}

// Returns the address of the icon of a file, by its extension
function fileIcon(name) {
  const extension = name.split('.').pop();
  return `/img/files/${FILE_ICONS.includes(extension) ? extension : 'file'}.svg`;
}

// An error that means that the server or the judge could not be reached, not that the request was
// wrong. The connection is checked again after it
class ConnectionError extends Error {}

// Monaco name of each programming language of VygOJ. vygoj.json may write a language by its
// name or by its extension (LANGUAGE_EXTENSIONS in vyg.py), so keys are in lowercase.
const monacoLanguageFor = {
  ale: 'alecci',
  alecci: 'alecci',
  c: 'c',
  'c++': 'cpp',
  cpp: 'cpp',
  java: 'java',
  python: 'python',
  py: 'python',
};

// Returns whether the page is the review of a student by their professor (data-review of #problem):
// the solution of the student, which the professor changes and runs without saving it
function isReview() {
  return document.getElementById('problem')?.dataset.review !== undefined;
}

// Returns where the page keeps the settings and the drafts (encrypted, see drafts.js) of each
// problem: localStorage, or sessionStorage in a review, so the changes of the professor stay only
// in this tab, and the review in another tab starts with the last version of the student
function storage() {
  return isReview() ? window.sessionStorage : window.localStorage;
}

// Returns the URL of a path below the one of this page, e.g. /versions, with the parameters
// ({ name: value }) and the section or the repo that the professor chose in the course page, if any
// (?section=<id> or ?repo=<id>), so the server answers it with the version of the problem that the
// page shows
function pageUrl(path, parameters = {}) {
  const query = new URLSearchParams(parameters);
  const chosen = new URLSearchParams(window.location.search);
  ['section', 'repo'].filter((name) => chosen.has(name)).forEach((name) => {
    query.set(name, chosen.get(name));
  });
  const text = query.toString();
  return `${window.location.pathname}${path}${text && `?${text}`}`;
}

function loadConfig(key) {
  return storage().getItem(`${key}:${window.location.pathname}`);
}

// Returns a limit of the solutions that the judge accepts, which the page gets in a data-*
// attribute of #problem, e.g. limit('maxSolutionFiles') from data-max-solution-files
// (MAX_SOLUTION_* of config.py). Sizes are bytes of UTF-8. The server checks them again
function limit(name) {
  return Number(document.getElementById('problem')?.dataset[name]) || 0;
}

// Returns the bytes of the text in UTF-8, the unit of the limits of the judge
function utf8Size(text) {
  return new TextEncoder().encode(text).length;
}

function saveConfig(key, value) {
  storage().setItem(`${key}:${window.location.pathname}`, value);
}

// Returns the files ({ name: code }) if they are a solution in the language, or null if they are
// not: up to limit('maxSolutionFiles') files, the main file first, with the extensions of the
// language. Some files of a solution (mainFirst false, e.g. the copies before Clear or Revert) may
// lack the main file, and any of them may have its extension. localStorage and the server are
// untrusted, and their values may be invalid or old
function validFiles(files, language, mainFirst = true) {
  const entries = files && typeof files === 'object' ? Object.entries(files) : [];
  const extensions = (index) => (mainFirst
    ? fileExtensions(language, index === 0)
    : [...fileExtensions(language, true), ...fileExtensions(language, false)]);
  const valid = entries.length > 0 && entries.length <= limit('maxSolutionFiles')
    && entries.every(([name, code], index) => typeof code === 'string'
      && extensions(index).includes(name.match(SOLUTION_FILE_PATTERN)?.[1]));
  return valid ? files : null;
}

// Returns the files of a solution in the language ({ name: code }) in JSON, or null if the text is
// not a solution, as validFiles() checks it
function parseFiles(text, language, mainFirst = true) {
  try {
    return validFiles(JSON.parse(text), language, mainFirst);
  } catch {
    return null;
  }
}

// Returns the draft of the files of a solution in the language from its JSON, { files, version,
// time }, or null if its files are not valid (validFiles()): version is the last version of the
// solution in the server (its commit) that this browser knew when it wrote the files, or null, and
// time the moment of their last edit, in milliseconds by the clock of this computer, or 0
function parseDraft(text, language) {
  try {
    const { files, version, time } = JSON.parse(text);
    const valid = validFiles(files, language);
    return valid && {
      files: valid,
      version: typeof version === 'string' && COMMIT.test(version) ? version : null,
      time: Number.isFinite(time) ? time : 0,
    };
  } catch {
    return null;
  }
}

// Returns the test cases of the user in JSON with only the fields that the student repo keeps,
// the description in one line, to compare them with the ones that it has
function testsJson(tests) {
  return JSON.stringify(tests.map((test) => [...TEST_PARTS.map((part) => test[part] ?? ''),
    String(test.description ?? '').split(/\s+/).filter(Boolean).join(' ')]));
}

// Writes each line of the text as a command line argument in single quotes, so the backend, which
// splits them as a shell would, gets each line whole. A single quote in a line closes the quotes,
// goes escaped, and opens them again: it's -> 'it'\''s'. Empty lines are skipped
function quoteLines(text) {
  return text.split(/\r?\n/).filter((line) => line)
    .map((line) => `'${line.replaceAll("'", "'\\''")}'`).join(' ');
}

// Returns the lineNumbers option of Monaco for an output that the backend sent from the line
// `first` of the whole output (stdout_line or stderr_line of a TestCaseResult), after a line that
// marks the part cut before it, which has no number; or the usual numbers if first is 0
function outputLineNumbers(first) {
  return first ? (line) => (line === 1 ? '' : `${first + line - 2}`) : 'on';
}

// Returns the input of a test case to compare it with others: its arguments with each run of white
// space as one space, and its standard input with \n as line ending, without spaces and tabs at the
// end of its lines, nor new lines at its end, as input_key() of problem_controller.py
function inputKey(args, stdin) {
  const lines = stdin.replace(/\r\n?/g, '\n').split('\n').map((line) => line.replace(/[ \t]+$/, ''));
  return JSON.stringify([args.replace(/[ \t\r\n]+/g, ' ').replace(/^ | $/g, ''),
    lines.join('\n').replace(/\n+$/, '')]);
}

// Returns the test cases that the student wrote (tests) for the ones that the problem requires
// (min_solution_tests), given their results in the same order, as { reasons, counted, failed,
// credit }. The ones that count have an expected output or error, and an input different from the
// visible test cases of the problem and from the ones before them that count. reasons has why each
// one does not count: null if it counts, 'output' if it has no expected output nor error, or the
// number of the tab of the test case whose input it repeats. counted and failed are how many
// count, and how many of them failed: a test case without a result failed. credit is how many earn
// their points: the ones that count, up to the minimum, less one for each of them that failed, down
// to 0. The server grades with solution_test_credit() of problem_controller.py, which does the same
function requiredTests(problem, tests, results) {
  if (problem.min_solution_tests <= 0) {
    return {
      reasons: tests.map(() => null), counted: 0, failed: 0, credit: 0,
    };
  }
  // The number of the tab of each input that the test cases of the student may not repeat
  const inputs = new Map();
  problem.tests.forEach((test, index) => {
    const key = inputKey(test.args, test.stdin);
    if (!test.hidden && !inputs.has(key)) {
      inputs.set(key, index + 1);
    }
  });
  const reasons = tests.map((test, index) => {
    const key = inputKey(test.args ?? '', test.stdin ?? '');
    if (!test.stdout && !test.stderr) {
      return 'output';
    }
    if (inputs.has(key)) {
      return inputs.get(key);
    }
    inputs.set(key, problem.tests.length + index + 1);
    return null;
  });
  const counted = reasons.filter((reason) => reason === null).length;
  const failed = reasons.filter((reason, index) => reason === null
    && results[index]?.status !== Status.PASSED).length;
  const credit = Math.max(Math.min(counted, problem.min_solution_tests) - failed, 0);
  return {
    reasons, counted, failed, credit,
  };
}

function hideElement(id) {
  const element = document.getElementById(id);
  console.assert(element);
  element.hidden = true;
}

function showElement(id) {
  const element = document.getElementById(id);
  console.assert(element);
  element.hidden = false;
}

class ProblemManager {
  // Singleton instance
  constructor() {
    // References to all editors used in the problem page
    this.editors = []; // monaco.editor.IStandaloneCodeEditor
    // The problem model fetched from server
    this.problem = null; // class Problem instance
    // Index of the current shown test case
    this.activeTestCaseIndex = 0;
    // Test cases that the user wrote, after the ones of the problem, from their student repo. Null
    // until they are loaded, and then runs send them
    this.userTests = null; // Array of { args, stdin, stdout, stderr }
    // The Run button element. Only logged users open the problem page: visitors go to the login
    this.runButton = null; // HTMLButtonElement
    // The Save button of the toolbar of the code editor, which commits the solution without
    // running it. Null in the review of a student, which saves nothing
    this.saveButton = null; // HTMLButtonElement
    // True after the deadline of the problem, for the students of a section: they read their
    // solution, but do not change, save, nor run it, which the server rejects
    this.readOnly = false; // boolean
    // Clears the result of the last save next to the Save button after SAVE_STATUS_TIME
    this.saveStatusTimer = null; // number
    // The result after running the user code
    this.result = null; // class ExecutionResult instance
    // Whether each test case of the last run, by the index of its tab, only ran without comparing
    // its outputs: the ones of the user without an expected output nor error. Taken when the run
    // was sent, so writing an expected output does not change the result until the next run
    this.unjudged = []; // Array of boolean
    // True while a run is waiting for its result
    this.running = false; // boolean
    // True while a save is waiting for its answer
    this.saving = false; // boolean
    // False while the connection with the frontend or the backend is lost
    this.online = true; // boolean
    // False while the code editor shows code that is already stored (when loading it, or when
    // another tab changed it), so the change is not saved again. Saving it again made tabs of the
    // same problem send each other old versions of the code forever
    this.savesCode = true;
    // The files of the solution in the chosen language, by name in the order of their tabs, the
    // main file first. Each Monaco model keeps the code, Undo history, and diagnostics of a file
    this.files = new Map(); // Map of string to monaco.editor.ITextModel
    // Cursor and scroll of each file while the editor shows another one, by name
    this.viewStates = new Map(); // Map of string to monaco.editor.ICodeEditorViewState
    // Cursor and scroll of the files of each window while it shows another one, by model
    this.sideViewStates = new WeakMap(); // WeakMap of HTMLElement to WeakMap
    // Windows made so far, which numbers the id of the editor of each one
    this.sideCount = 0; // number
    // Ends the open field of the name of a file, if any, as when it loses the focus
    this.finishFileName = null; // function
    // Versions of the solution that the runs and saves of the user stored in the chosen language,
    // from the oldest to the newest, as [commit, time in seconds] pairs, for the slider of the
    // toolbar
    this.versions = []; // Array
    // Files of the versions already fetched, by language and commit, which never change
    this.versionFiles = new Map(); // Map of string to Object
    // Files of the solution while the slider shows a version, shown again at the end of the
    // slider. Null while the editor shows them
    this.currentFiles = null; // Object
    // The last version of the solution in the chosen language (its commit) that this browser knew
    // when it wrote the files, kept with them in their draft: the last one after a run or save of
    // this page, or the one that the editor took from the server. Null if it knew none
    this.knownVersion = null; // string
    // The moment of the last edit of the files in the chosen language, in milliseconds by the clock
    // of this computer, kept with them in their draft. Null while the browser has no draft of them
    this.editTime = null; // number
    // The files of the last version of the solution in the chosen language in the student repo,
    // null if it has none, or undefined while they are not known. The page has unsaved changes
    // when the files in the editor differ from them (or from the initial code without versions)
    this.savedFiles = undefined; // Object
    // The test cases of the user in the student repo (testsJson()), null while they are not known
    this.savedTests = null; // string
    // True when the user chose to leave the page with unsaved changes, so it does not ask again
    this.leaving = false; // boolean
    // Suggestions of the language server for the chosen language, null if it has none
    this.languageClient = null; // LanguageClient
    // The drafts of the user in this problem, encrypted in the storage of the page. It keeps none
    // until their key is ready
    this.drafts = new Drafts(storage()); // Drafts
  }

  static main() {
    const instance = new ProblemManager();
    instance.setup();
  }

  // TODO: Problem statement may have source code snippets, highlight them using a client library
  // such as highlight.js or prismjs
  async setup() {
    try {
      const drafts = Drafts.open(storage(), document.getElementById('problem').dataset.draftKey);
      this.setupReferences();
      this.openStatementLinksInNewTab();
      ProblemManager.setupLayoutMenu();
      this.setupCodeEditor();
      this.setupTestCaseEditors();
      await this.fetchProblem();
      this.drafts = await drafts;
      await this.loadUserCode();
      this.setupVersions();
      this.loadTestCases();
      this.setupRunEnvironment();
      this.setupLeaving();
      whenClosed(() => this.showReadOnly());
    } catch (error) {
      console.error(error);
      const message = error instanceof Error ? error.message : String(error);
      this.updateCompileOutput(message);
    }
  }

  setupReferences() {
    // Visitors never get the page (require_login() of the server), so the button is there
    this.runButton = document.getElementById('run_button');
    this.saveButton = document.getElementById('save_button');
    // The server shows the notice in the page of a problem whose deadline passed
    this.readOnly = document.getElementById('closed_notice')?.hidden === false;
  }

  // Leaves the solution and the test cases of the user only to be read after the deadline: their
  // editors, the buttons that change them, and Run and Save
  showReadOnly() {
    this.readOnly = true;
    // The name of a file that the user was writing is dropped
    this.finishFileName?.('blur');
    this.languageClient?.close();
    this.languageClient = null;
    const editors = document.querySelectorAll('.solution monaco-editor');
    editors.forEach((editor) => editor.toggleAttribute('readonly', true));
    ['cut', 'paste', 'undo', 'redo', 'clear', 'revert'].forEach((action) => {
      document.getElementById(`${action}_button`).disabled = true;
    });
    document.getElementById('run_hint').hidden = true;
    this.showTabs();
    this.selectFile(this.selectedFile());
    this.showSides();
    if (this.problem.tests.length === 0) {
      ['args', 'active_test_input']
        .forEach((id) => document.getElementById(id).toggleAttribute('readonly', true));
    } else {
      if (this.userTests) {
        this.showUserTabs();
      }
      this.showTestCase(this.activeTestCaseIndex);
    }
    this.updateButtons();
  }

  // Open the statement links in a new tab, so students do not leave their solution.
  // Links to sections of the statement itself (#id) stay in this tab. The opened page must not
  // get a reference to this tab (window.opener), or it could navigate it to a fake login page
  // eslint-disable-next-line class-methods-use-this
  openStatementLinksInNewTab() {
    const links = document.querySelectorAll('.statement a[href]:not([href^="#"])');
    links.forEach((link) => {
      link.setAttribute('target', '_blank');
      link.setAttribute('rel', 'noopener noreferrer');
    });
  }

  // The layout chosen in the toolbar menu and the size given to the statement with its corner
  // handle are remembered for each problem. Each layout has its own statement size
  static setupLayoutMenu() {
    const menu = document.getElementById('layouts');
    const statement = document.querySelector('.problem > .description');
    const sizeKey = () => `size:${menu.elements.layout.value}`;
    // CSS resize writes the size in the style attribute. Only the width and height are kept, and
    // the browser ignores them if localStorage has invalid values
    const restoreSize = () => {
      const [width = '', height = ''] = (loadConfig(sizeKey()) || '').split(';');
      Object.assign(statement.style, { width, height });
    };
    menu.elements.layout.value = loadConfig('layout') || 'top';
    restoreSize();
    menu.addEventListener('change', () => {
      saveConfig('layout', menu.elements.layout.value);
      restoreSize();
    });
    new ResizeObserver(() => saveConfig(sizeKey(), `${statement.style.width};${statement.style.height}`))
      .observe(statement);
    // Double clicking the corner handle gives the statement back the size of its layout, the one
    // it has the first time the page is loaded. Browsers send no events of the handle itself, so
    // the double click is taken on the statement, inside the square of the handle
    statement.addEventListener('dblclick', (event) => {
      if (ProblemManager.isOnResizeHandle(statement, event)) {
        Object.assign(statement.style, { width: '', height: '' });
        saveConfig(sizeKey(), ';');
      }
    });
  }

  // True if the mouse event happened on the corner handle of the given element with CSS resize:
  // the bottom right corner, or the bottom left one when its direction is right to left
  static isOnResizeHandle(element, { clientX, clientY }) {
    const { left, right, bottom } = element.getBoundingClientRect();
    const rightToLeft = window.getComputedStyle(element).direction === 'rtl';
    const fromSide = rightToLeft ? clientX - left : right - clientX;
    const fromBottom = bottom - clientY;
    return [fromSide, fromBottom].every((distance) => distance >= 0
      && distance <= RESIZE_HANDLE_SIZE);
  }

  setupCodeEditor() {
    const codeEditor = document.getElementById('code_editor');
    const { editor } = codeEditor;
    // The language chosen in the menu of the toolbar is remembered for each problem, and the
    // highlighting follows it. A problem without a language of its own starts with the last one
    // the user chose in any problem, if it offers it. Languages that the problem does not offer
    // (or invalid ones in localStorage) are skipped, and the first one of the problem is the last
    // choice. Its button shows the chosen language. A review starts with the language of the last
    // version of the student (data-language)
    const languageMenu = document.getElementById('languages');
    const radios = [...languageMenu.querySelectorAll('input[name="language"]')];
    const chosen = [loadConfig('language'), document.getElementById('problem')?.dataset.language,
      window.localStorage.getItem('language')]
      .map((language) => radios.find((radio) => radio.value === language)).find(Boolean);
    if (chosen) {
      chosen.checked = true;
    }
    const showLanguage = () => {
      document.getElementById('language_name').textContent = ProblemManager.language();
    };
    showLanguage();
    // Only a choice of the user becomes the last language, not the one a problem starts with, nor
    // the one of a review
    languageMenu.addEventListener('change', () => {
      if (!isReview()) {
        window.localStorage.setItem('language', ProblemManager.language());
      }
      showLanguage();
    });
    this.editors.push(editor);
    // The editor is as tall as its code (--fitted-height, between the min-height and max-height of
    // the CSS), until the user gives it another height with its corner handle, and in a split it
    // shares the height of the split. It keeps its height while the slider shows versions, so the
    // page does not jump with each one
    editor.onDidContentSizeChange(() => this.fitHeight());
    // Another tab of this problem saved its files for the chosen language: show them here too.
    // Events arrive late, so an event whose files are not the stored ones anymore is old, and it
    // is ignored, also after decrypting them. The files keep the Undo history of this tab (see
    // showFiles())
    window.addEventListener('storage', async (event) => {
      const language = ProblemManager.language();
      const name = `files:${language}`;
      if (event.storageArea !== storage() || !Drafts.isKeyOf(event.key, name)) {
        return;
      }
      // A name that the student is writing ends first, as when its field loses the focus. If it
      // makes a file, the files of this tab are newer, and they go to the other tab instead
      this.finishFileName?.('blur');
      const draft = parseDraft(await this.drafts.decrypt(name, event.newValue), language);
      if (draft && event.newValue === storage().getItem(event.key)
        && language === ProblemManager.language()) {
        ({ version: this.knownVersion, time: this.editTime } = draft);
        if (JSON.stringify(draft.files) !== JSON.stringify(this.getFiles())) {
          this.showStoredCode(() => this.showFiles(draft.files));
        }
      }
    });
    // Clicking a line of the diagnostics about a line of the code goes to its file and its code
    document.getElementById('diagnostics').addEventListener('click', ({ target }) => {
      const { index, file } = target.closest('button')?.dataset ?? {};
      if (index) {
        this.selectFile(file);
        codeEditor.goToDiagnostic(Number(index));
      }
    });
    this.setupFileTabs();
  }

  // The language chosen in the menu of the toolbar, empty if the problem has none
  static language() {
    return document.querySelector('#languages input:checked')?.value ?? '';
  }

  // The tabs of the files of the solution. Selecting a tab shows its file in the editor, the +
  // button adds a file, and double clicking a tab or F2 renames its file, and its cross or Delete
  // closes it, except the main file
  setupFileTabs() {
    const tabControl = document.querySelector('.solution > tab-control');
    // The change events of the field of a name and of the list of languages also reach it
    tabControl.addEventListener('change', ({ target, detail }) => target === tabControl
      && this.selectFile([...this.files.keys()][detail]));
    const list = tabControl.querySelector('[role="tablist"]');
    const fileOf = (target) => target.closest('[role="tab"]')?.dataset.file;
    // In the capture phase, before the tab control selects the tab of the cross
    list.addEventListener('click', (event) => {
      if (event.target.closest('.close')) {
        event.stopPropagation();
        this.closeFile(fileOf(event.target));
      }
    }, true);
    list.addEventListener('dblclick', ({ target }) => this.renameFile(fileOf(target)));
    list.addEventListener('keydown', (event) => {
      if (event.key === 'F2') {
        this.renameFile(fileOf(event.target));
      } else if (event.key === 'Delete') {
        this.closeFile(fileOf(event.target));
      }
    });
    document.getElementById('add_file').addEventListener('click', () => this.editFileName());
    this.setupSides(list, fileOf);
  }

  // A tab dragged out of a row of tabs, of the code editor or of a window, becomes a window over
  // the page with its file selected, and with the tabs of all the files, as the code editor and
  // every window, so the student pulls out the files as many times as wanted. Ctrl+\ in a tab does
  // the same, with the new window at the right of the pane of the tab. Dragging the empty part of
  // the row of the tabs of a window moves it, and its cross closes it. As the groups of editors of
  // Visual Studio Code, dropping a window on the tabs of the code editor or of another window shows
  // its file there and closes it, and dropping it on a side of a pane (the code editor or a window
  // at its side) splits the pane, as many times as the student wants. The editors share the model
  // of each file, so the code, Undo history, and diagnostics are the same in all of them
  setupSides(list, fileOf) {
    const panes = document.querySelector('.solution .panes');
    const code = document.getElementById('code_editor');
    // Where the window would go with the pointer there: in the tabs of the code editor or of
    // another window ('tabs'), or at the nearest side of a pane under the pointer when it is on its
    // outer third, as in Visual Studio Code. Null elsewhere, so the window floats
    const zone = (side, { clientX, clientY }) => {
      const others = [...panes.querySelectorAll('.side')].filter((other) => other !== side);
      const tabs = [list, ...others].find((element) => isOver((element === list ? list
        : element.querySelector('[role="tablist"]')).getBoundingClientRect(), clientX, clientY));
      if (tabs) {
        return [tabs, 'tabs'];
      }
      const pane = [code, ...others.filter((other) => !other.hasAttribute('data-floating'))]
        .find((element) => isOver(element.getBoundingClientRect(), clientX, clientY));
      const box = pane?.getBoundingClientRect();
      const distances = box && Object.entries({
        left: (clientX - box.left) / box.width,
        right: (box.right - clientX) / box.width,
        top: (clientY - box.top) / box.height,
        bottom: (box.bottom - clientY) / box.height,
      }).sort(([, first], [, second]) => first - second);
      return distances?.[0][1] < 1 / 3 ? [pane, distances[0][0]] : null;
    };
    // Moves the window that sideAt returns for each move (null while there is none yet) with the
    // pointer, which holds the point (dx, dy) of its row of tabs, or the middle of the row without
    // dx, anywhere in the page, and the place of the pane where it would go is tinted (data-drop)
    const drag = (down, sideAt, dx, dy) => {
      let side = null;
      let drop = null;
      ProblemManager.dragPointer(down, (event) => {
        side ??= sideAt(event);
        if (!side) {
          return;
        }
        if (!side.hasAttribute('data-floating')) {
          ProblemManager.floatSide(side);
        }
        const origin = side.offsetParent.getBoundingClientRect();
        side.style.setProperty('--left', `${event.clientX - origin.left - (dx ?? side.offsetWidth / 2)}px`);
        side.style.setProperty('--top', `${event.clientY - origin.top - dy}px`);
        drop?.[0].removeAttribute('data-drop');
        drop = zone(side, event);
        if (drop) {
          const [pane, where] = drop;
          pane.dataset.drop = where;
        }
      }, (released) => {
        drop?.[0].removeAttribute('data-drop');
        if (released && drop?.[1] === 'tabs') {
          this.joinSide(side, drop[0] === list ? null : drop[0]);
        } else if (released && drop) {
          ProblemManager.dockSide(side, ...drop);
        }
      });
    };
    // A tab dragged out of its row, above or below it, shows its file in a new window. A finger on
    // the tabs scrolls the page, so only a mouse or a pen drags them
    const dragTab = (down, row) => {
      const name = fileOf(down.target);
      drag(down, ({ clientY }) => {
        const { top, bottom } = row.getBoundingClientRect();
        return clientY >= top && clientY <= bottom ? null : this.newSide(name);
      }, null, 12);
    };
    list.addEventListener('pointerdown', (down) => {
      if (fileOf(down.target) && !down.target.closest('.close') && down.pointerType !== 'touch') {
        dragTab(down, list);
      }
    });
    // In a window, a tab with others in its row leaves it, and the row of the tabs moves the window
    panes.addEventListener('pointerdown', (down) => {
      const row = down.target.closest('.side > [role="tablist"]');
      if (row && fileOf(down.target) && row.children.length > 1 && down.pointerType !== 'touch') {
        dragTab(down, row);
      } else if (row) {
        const side = row.parentElement;
        const { left, top } = side.getBoundingClientRect();
        drag(down, () => side, down.clientX - left, down.clientY - top);
      }
    });
    list.closest('tab-control').addEventListener('keydown', ({ ctrlKey, key, target }) => {
      const name = fileOf(target);
      if (name && ctrlKey && key === '\\') {
        ProblemManager.dockSide(this.newSide(name), target.closest('.side:not([data-floating])') ?? code, 'right');
      }
    });
    panes.addEventListener('click', ({ target }) => {
      if (target.closest('.side > .close_window')) {
        ProblemManager.closeSide(target.closest('.side'));
        this.editors[0].focus();
      }
    });
  }

  // Follows the drag of the pointer that went down with the main button, with pointer events, which
  // work alike with a mouse, a pen, or a finger, and in every browser (the drag and drop of HTML
  // did not drop in Firefox), in the capture phase, before Monaco. Each move after the first
  // pixels calls move with its event, and the end calls end, with true if the pointer was released
  static dragPointer(down, move, end) {
    if (down.button !== 0) {
      return;
    }
    const drag = new AbortController();
    let moved = false;
    document.addEventListener('pointermove', (event) => {
      moved ||= Math.hypot(event.clientX - down.clientX, event.clientY - down.clientY) > 4;
      if (moved) {
        move(event);
      }
    }, { signal: drag.signal, capture: true });
    ['pointerup', 'pointercancel'].forEach((type) => document.addEventListener(type, () => {
      drag.abort();
      if (moved) {
        end(type === 'pointerup');
      }
    }, { signal: drag.signal, capture: true }));
  }

  // Returns a new window over the page with the tabs of all the files, and the given one selected
  // (data-file), which its tab control changes with a change event
  newSide(name) {
    const side = document.importNode(document.getElementById('side_window').content.firstElementChild, true);
    this.sideCount += 1;
    const editor = side.querySelector('monaco-editor');
    editor.id = `side_editor_${this.sideCount}`;
    editor.toggleAttribute('readonly', this.readOnly);
    side.dataset.file = name;
    side.dataset.floating = '';
    side.addEventListener('change', ({ target, detail }) => {
      if (target === side) {
        side.dataset.file = [...this.files.keys()][detail];
        this.showSide(side);
      }
    });
    document.querySelector('.solution .panes').append(side);
    this.showSide(side);
    return side;
  }

  // Shows the file of the window in the other window, or in the code editor without one, and
  // closes the window
  joinSide(side, other) {
    if (other) {
      other.dataset.file = side.dataset.file;
      this.showSide(other);
    } else {
      this.selectFile(side.dataset.file);
    }
    ProblemManager.closeSide(side);
  }

  // The windows that show the file show it with its new name. Names of files are letters, digits,
  // _, -, and dots, so they fit in the selector
  static renameInSides(name, newName) {
    document.querySelectorAll(`.solution .side[data-file="${name}"]`)
      .forEach((side) => { side.dataset.file = newName; });
  }

  // Takes the window out of its split, to the end of the panes, and a split with one pane left
  // becomes that pane
  static leaveSplit(side) {
    const split = side.parentElement;
    side.closest('.panes').append(side);
    if (split.matches('.split') && split.children.length === 1) {
      split.replaceWith(split.firstElementChild);
    }
  }

  // Makes the window float over the page where it is, positioned in the page
  static floatSide(side) {
    const box = side.getBoundingClientRect();
    ProblemManager.leaveSplit(side);
    side.dataset.floating = '';
    const origin = side.offsetParent.getBoundingClientRect();
    side.style.setProperty('--left', `${box.left - origin.left}px`);
    side.style.setProperty('--top', `${box.top - origin.top}px`);
  }

  // Docks the floating window at the side ('left', 'right', 'top', or 'bottom') of the pane, in
  // the split of the pane if it goes in that direction, or in a new split in its place. The code
  // editor in a split shares its height, not the one of its corner handle
  static dockSide(side, pane, where) {
    const direction = where === 'left' || where === 'right' ? 'row' : 'column';
    let split = pane.parentElement;
    delete side.dataset.floating;
    side.removeAttribute('style');
    pane.style.removeProperty('height');
    if (!split.matches(`.split[data-direction="${direction}"]`)) {
      split = document.createElement('div');
      split.className = 'split';
      split.dataset.direction = direction;
      pane.replaceWith(split);
      split.append(pane);
    }
    if (where === 'left' || where === 'top') {
      pane.before(side);
    } else {
      pane.after(side);
    }
  }

  // Removes the window, and its editor, but not the model of its file
  static closeSide(side) {
    if (side) {
      ProblemManager.leaveSplit(side);
      side.querySelector('monaco-editor').editor.dispose();
      side.remove();
    }
  }

  // Shows the tabs of each window and its selected file
  showSides() {
    document.querySelectorAll('.solution .side').forEach((side) => this.showSide(side));
  }

  // Shows a tab for each file of the solution, and the file of the window, or the main file if the
  // solution does not have it (e.g. in a version of the slider or in another language), in its
  // editor, with its cursor and scroll there
  showSide(side) {
    const names = [...this.files.keys()];
    const { editor } = side.querySelector('monaco-editor');
    if (!names.includes(side.dataset.file)) {
      [side.dataset.file] = names;
    }
    side.querySelector('[role="tablist"]')
      .replaceChildren(...names.map((name) => ProblemManager.fileTab(name, false, false)));
    side.update();
    const model = this.files.get(side.dataset.file);
    if (model !== editor.getModel()) {
      const views = this.sideViewStates.get(side) ?? new WeakMap();
      this.sideViewStates.set(side, views);
      if (editor.getModel()) {
        views.set(editor.getModel(), editor.saveViewState());
      }
      editor.setModel(model);
      editor.restoreViewState(views.get(model) ?? null);
    }
    side.selectedIndex = names.indexOf(side.dataset.file);
    editor.updateOptions({ ariaLabel: side.dataset.file });
  }

  // Saves the files ({ name: code }) as the draft of the chosen language, with the last version
  // that this browser knew and the time of their last edit
  saveDraft(files) {
    this.editTime ??= Date.now();
    const draft = { files, version: this.knownVersion, time: this.editTime };
    this.drafts.save(`files:${ProblemManager.language()}`, JSON.stringify(draft));
  }

  // The files of the solution as { name: code }, the main file first
  getFiles() {
    return Object.fromEntries([...this.files].map(([name, model]) => [name, model.getValue()]));
  }

  // Saves the files of the solution in this browser, edited now. Changing them makes them the
  // current files at the end of the slider of the versions
  saveFiles() {
    this.editTime = Date.now();
    this.saveDraft(this.getFiles());
    const slider = document.getElementById('version');
    if (slider && this.currentFiles !== null) {
      this.currentFiles = null;
      slider.value = slider.max;
      this.updateVersionName();
      this.fitHeight();
    }
  }

  // Makes the code editor as tall as its code, unless the slider shows a version
  fitHeight() {
    if (this.currentFiles === null) {
      const height = this.editors[0].getContentHeight();
      document.getElementById('code_editor').style.setProperty('--fitted-height', `${height}px`);
    }
  }

  // Name of the main file of the solution, its first one, which the student may rename
  mainFile() {
    return this.files.keys().next().value;
  }

  // Name of the file in the editor
  selectedFile() {
    const model = this.editors[0].getModel();
    return [...this.files].find(([, file]) => file === model)?.[0];
  }

  // Shows the file in the editor with its cursor and scroll, or the main file if there is no file
  // of that name, and selects its tab
  selectFile(name) {
    const editor = this.editors[0];
    const model = this.files.get(name) ?? this.files.values().next().value;
    if (model !== editor.getModel()) {
      const selected = this.selectedFile();
      if (selected) {
        this.viewStates.set(selected, editor.saveViewState());
      }
      editor.setModel(model);
      editor.restoreViewState(this.viewStates.get(name) ?? null);
    }
    document.querySelector('.solution > tab-control').selectedIndex = [...this.files.values()].indexOf(model);
  }

  // Shows the files ({ name: code }) in their tabs, the main file first. Files of the same name
  // keep their model, so the change is a step of their Undo history, and the others are created
  // or removed. The code of backups ({ name: code }) goes first in the history of a new file, so
  // Undo brings it back
  showFiles(files, backups = {}) {
    const selected = this.selectedFile();
    const old = this.files;
    const language = monacoLanguageFor[ProblemManager.language().toLowerCase()] || 'plaintext';
    const write = (model, text) => {
      if (model.getValue() !== text) {
        model.pushStackElement();
        model.pushEditOperations([], [{ range: model.getFullModelRange(), text }], () => null);
        model.pushStackElement();
      }
    };
    this.files = new Map(Object.entries(files).map(([name, code]) => {
      let model = old.get(name);
      if (!model) {
        model = monaco.editor.createModel(backups[name] ?? code, language, fileUri(name));
        model.updateOptions({ tabSize: 2 }); // Google code style
        // The student edits the file in any of the editors
        model.onDidChangeContent(() => {
          document.getElementById('code_editor').moveDiagnostics(model);
          if (this.savesCode) {
            this.saveFiles();
          }
          this.updateButtons();
        });
      }
      write(model, code);
      return [name, model];
    }));
    this.showTabs();
    this.selectFile(selected);
    this.showSides();
    old.forEach((model, name) => !this.files.has(name) && model.dispose());
    // The cursors of the files that are gone are not needed anymore
    [...this.viewStates.keys()].filter((name) => !this.files.has(name))
      .forEach((name) => this.viewStates.delete(name));
    this.updateButtons();
  }

  // Makes a tab for each file, and the + button is disabled when the solution has the most files,
  // or the language takes one file
  showTabs() {
    const main = this.mainFile();
    const tabs = [...this.files.keys()]
      .map((name) => ProblemManager.fileTab(name, name !== main && !this.readOnly, !this.readOnly));
    const tabControl = document.querySelector('.solution > tab-control');
    tabControl.querySelector('[role="tablist"]').replaceChildren(...tabs);
    tabControl.update();
    document.getElementById('add_file').disabled = this.readOnly
      || this.files.size >= limit('maxSolutionFiles')
      || !SOLUTION_EXTENSIONS[ProblemManager.language()]?.length;
  }

  // Returns the tab of a file: the icon of its language, its name, and a cross that closes it if it
  // is closable (not the main file in the tabs of the code editor), with a title that says what the
  // mouse and the keys do, and if it can be renamed (in the tabs of the code editor)
  static fileTab(name, closable, renamable) {
    const tab = document.createElement('button');
    tab.type = 'button';
    tab.dataset.file = name;
    const icon = document.createElement('img');
    icon.src = fileIcon(name);
    icon.alt = '';
    // A dragged image would be dragged by the browser, not as the tab
    icon.draggable = false;
    // A long name is cut with an ellipsis, and the title shows it whole
    const label = document.createElement('span');
    label.className = 'file';
    label.textContent = name;
    tab.append(icon, label);
    // pybabel does not read _() in template literals
    const lines = [name, _('Drag it to see it in a window, or press %(keys)s to see it at the side', { keys: 'Ctrl+\\' })];
    if (renamable) {
      lines.push(closable ? _('Double click or F2 renames it, Delete closes it') : _('Double click or F2 renames it'));
    }
    if (closable) {
      const close = document.createElement('span');
      close.className = 'close material-symbols-outlined';
      close.ariaHidden = 'true';
      close.title = _('Close');
      close.textContent = 'close';
      tab.append(close);
    }
    tab.title = lines.join('\n');
    tab.setAttribute('aria-keyshortcuts', [renamable && 'F2', closable && 'Delete', 'Control+\\']
      .filter((key) => key).join(' '));
    return tab;
  }

  // Returns why the name is not valid for a new file of the solution, or for the new name of the
  // file current, or an empty text. The main file keeps the extension of the language. Names that
  // differ only in case are the same file in Windows
  fileNameError(name, current = null) {
    const extensions = fileExtensions(ProblemManager.language(), current === this.mainFile());
    const match = name.match(SOLUTION_FILE_PATTERN);
    if (!match || !extensions.includes(match[1])) {
      const list = extensions.map((extension) => `.${extension}`).join(' ');
      return _('Letters, digits, _ or - (not first), and one of the extensions %(extensions)s', { extensions: list });
    }
    const taken = [...this.files.keys()]
      .some((file) => file !== current && file.toLowerCase() === name.toLowerCase());
    return taken ? _('There is a file named %(file)s already', { file: name }) : '';
  }

  // Writes the name of a file in a field in the row of the tabs, as in Visual Studio Code: of a
  // new file at the end, or of the file of the given name in its tab. Enter keeps a valid name,
  // and shows why an invalid one is not valid. Escape, or leaving the field with an empty or
  // invalid name, cancels: a new file without a name is not created
  editFileName(name = null) {
    // One field at a time: the open one ends first
    this.finishFileName?.('blur');
    const list = document.querySelector('.solution > tab-control [role="tablist"]');
    const field = document.createElement('input');
    field.className = 'file_name';
    field.ariaLabel = name ? _('New name of %(file)s', { file: name }) : _('Name of the new file');
    field.value = name ?? '';
    field.spellcheck = false;
    const tab = name && [...list.children].find((element) => element.dataset.file === name);
    if (tab) {
      tab.replaceWith(field);
    } else {
      list.append(field);
    }
    field.focus();
    // As Visual Studio Code, the name is selected without its extension
    field.setSelectionRange(0, name ? name.lastIndexOf('.') : 0);
    let done = false;
    const finish = (keep) => {
      if (done) {
        return;
      }
      const newName = field.value.trim();
      const error = keep && newName && newName !== name ? this.fileNameError(newName, name) : '';
      if (error && keep === 'enter') {
        field.setCustomValidity(error);
        field.reportValidity();
        return;
      }
      done = true;
      this.finishFileName = null;
      if (keep && newName && newName !== name && !error) {
        // The files keep their order, with the new name in the place of the old one
        if (name) {
          ProblemManager.renameInSides(name, newName);
        }
        const files = name ? Object.fromEntries(Object.entries(this.getFiles())
          .map(([key, code]) => [key === name ? newName : key, code])) : { ...this.getFiles(), [newName]: '' };
        this.showFiles(files);
        this.selectFile(newName);
        this.saveFiles();
        this.editors[0].focus();
      } else {
        // Only the tab of the field comes back, so the rest of the row stays as it is
        if (tab) {
          field.replaceWith(tab);
        } else {
          field.remove();
        }
        // Escape or Enter give the focus back to the tabs, so the keyboard goes on there
        if (keep !== 'blur') {
          (tab || list.querySelector('[aria-selected="true"]'))?.focus();
        }
      }
    };
    this.finishFileName = finish;
    // The keys stay in the field: the arrows of the tab control and Delete do not reach the tabs
    field.addEventListener('keydown', (event) => {
      event.stopPropagation();
      if (event.key === 'Enter' || event.key === 'Escape') {
        event.preventDefault();
        finish(event.key === 'Enter' && 'enter');
      }
    });
    field.addEventListener('input', () => field.setCustomValidity(''));
    // After the click that took the focus, e.g. on another tab, so the click reaches its tab
    field.addEventListener('blur', () => setTimeout(() => finish('blur')));
  }

  // Edits the name of the file in its tab, also of the main file, which stays the first one
  renameFile(name) {
    if (this.files.has(name) && !this.readOnly) {
      this.editFileName(name);
    }
  }

  // Removes the file, after asking if it has code
  closeFile(name) {
    if (!this.files.has(name) || name === this.mainFile() || this.readOnly) {
      return;
    }
    const question = _('Do you want to close %(file)s? Its code will be deleted.', { file: name });
    // The native dialogs of the browser are enough for a simple confirmation
    // eslint-disable-next-line no-alert
    if (this.files.get(name).getValue().trim() && !window.confirm(question)) {
      return;
    }
    const files = this.getFiles();
    delete files[name];
    this.showFiles(files);
    this.saveFiles();
    // The tab of the closed file had the focus
    document.querySelector('.solution > tab-control [aria-selected="true"]').focus();
  }

  // Run the given function, that shows code already stored in the code editor, without saving it
  showStoredCode(show) {
    this.savesCode = false;
    try {
      show();
    } finally {
      this.savesCode = true;
    }
  }

  setupTestCaseEditors() {
    this.setupTestCaseEditor('active_test_input');
    this.setupTestCaseEditor('active_test_expected_output');
    this.setupTestCaseEditor('active_test_user_output');
    this.setupTestCaseEditor('active_test_expected_error');
    this.setupTestCaseEditor('active_test_user_error');
    // The diffs show spaces and tabs as the editors do. They also show the spaces at the start or
    // end of a line, that Monaco ignores by default, because the backend compares them
    document.querySelectorAll('.test_editors [diff]').forEach(({ editor }) => {
      editor.updateOptions({ renderWhitespace: 'all', ignoreTrimWhitespace: false });
    });
    document.getElementById('args').editor.updateOptions({ renderWhitespace: 'all' });
    ProblemManager.resizeTestCaseEditorsTogether();
    this.setupTestToolbar();
  }

  // Side by side, stretching one of these editors with its corner handle stretches the others of
  // its row too, so the row stays aligned. One below the other, each one keeps its own height
  static resizeTestCaseEditorsTogether() {
    const editors = document.querySelectorAll('#active_test monaco-editor');
    const observer = new ResizeObserver(([{ target }]) => {
      const { top } = target.getBoundingClientRect();
      editors.forEach((editor) => {
        if (editor.getBoundingClientRect().top === top) {
          editor.style.height = target.style.height;
        }
      });
    });
    editors.forEach((editor) => observer.observe(editor));
  }

  // The buttons of the toolbar of the test cases show or hide each part of the selected test
  // case, and turn the diff and the word wrap on or off. They stay as the user leaves them, in all
  // the problems
  setupTestToolbar() {
    // Problems without test cases (no tabs) need other parts, e.g. the arguments, so the browser
    // keeps their buttons apart
    const toolbar = document.querySelector('.test_cases [role="tablist"]') ? 'test_toolbar' : 'input_toolbar';
    document.querySelectorAll('.test_toolbar [data-part]').forEach((button) => {
      const key = `${toolbar}:${button.dataset.part}`;
      button.ariaPressed = window.localStorage.getItem(key) ?? button.ariaPressed;
      button.addEventListener('click', () => {
        button.ariaPressed = String(button.ariaPressed !== 'true');
        window.localStorage.setItem(key, button.ariaPressed);
        this.showParts();
      });
    });
    this.showParts();
    // The test cases fold away as the user leaves them, in all the problems
    const details = document.querySelector('details.test_cases');
    details.open = window.localStorage.getItem('test_cases') !== 'false';
    details.addEventListener('toggle', () => {
      window.localStorage.setItem('test_cases', details.open);
      // Closed, the list of tabs could not scroll to the selected one
      if (details.open && this.problem?.tests.length > 0) {
        details.querySelector('tab-control').selectedIndex = this.activeTestCaseIndex;
      }
    });
  }

  // Shows the parts of the test case at the index that the toolbar asks for. With the diff on,
  // after a run, a diff takes the place of the expected and the user outputs if any of them is
  // shown, and another one of the errors
  showParts(index = this.activeTestCaseIndex) {
    // Problems without test cases have no buttons of the expected parts nor of the diff
    const on = (part) => document.querySelector(`.test_toolbar [data-part="${part}"]`)?.ariaPressed === 'true';
    const diff = on('diff') && Boolean(this.result?.results[index]);
    document.getElementById('active_test_args_wrapper').hidden = !on('args');
    document.getElementById('active_test_input_wrapper').hidden = !on('input');
    document.querySelector('.test_editors .input').hidden = !on('args') && !on('input');
    ['output', 'error'].forEach((kind) => {
      const [expected, user] = [on(`expected_${kind}`), on(`user_${kind}`)];
      const combined = diff && (expected || user);
      document.querySelector(`.test_editors .${kind}`).hidden = !expected && !user;
      document.getElementById(`active_test_expected_${kind}_wrapper`).hidden = !expected || combined;
      document.getElementById(`active_test_user_${kind}_wrapper`).hidden = !user || combined;
      document.getElementById(`${kind}_diff_wrapper`).hidden = !combined;
    });
    const wordWrap = on('word_wrap') ? 'on' : 'off';
    const diffs = [...document.querySelectorAll('.test_editors [diff]')].map(({ editor }) => editor);
    const { editor: args } = document.getElementById('args');
    [...this.editors.slice(1), args, ...diffs]
      .forEach((editor) => editor.updateOptions({ wordWrap }));
  }

  setupTestCaseEditor(id) {
    const { editor } = document.getElementById(id);
    editor.updateOptions({ renderWhitespace: 'all' });
    this.editors.push(editor);
  }

  async fetchProblem() {
    console.assert(this.problem === null);
    const message = { action: 'fetch_problem' }; // Message object
    try {
      this.problem = new Problem(await ProblemManager.sendJson(message, FETCH_TIMEOUT));
    } catch (error) {
      throw Error(`could not load the problem: ${error.message}`);
    }
  }

  // Post the object as JSON and return the JSON answer. The server answers errors with a JSON
  // object such as {error: '...'}, but proxies may answer with HTML pages, so both are thrown.
  // A request without answer after timeout milliseconds is aborted. Failed connections, timeouts,
  // and unreachable judges are thrown as ConnectionError
  static async sendJson(object, timeout, uri = '') {
    const params = ProblemManager.createMessage(object);
    params.signal = AbortSignal.timeout(timeout);
    let response = null;
    let json = null;
    try {
      response = await fetch(uri || window.location.href, params);
      json = await response.json().catch(() => null);
    } catch (error) {
      if (error.name === 'TimeoutError') {
        const seconds = timeout / 1000;
        throw new ConnectionError(_('the server did not answer in %(seconds)s seconds', { seconds }));
      }
      // fetch() rejects with a TypeError when the network or the server is down
      const { message } = error;
      throw new ConnectionError(_('could not connect to the server (%(message)s)', { message }));
    }
    if (!response.ok || !json || json.error) {
      const { status, statusText: text } = response;
      const message = json?.error || _('the server answered %(status)s %(text)s', { status, text });
      throw UNREACHABLE_STATUSES.includes(response.status)
        ? new ConnectionError(message) : new Error(message);
    }
    return json;
  }

  // TODO(jhc): Uniform with Message() object
  static createMessage(object, method = 'POST') {
    const { csrfToken = '', sectionCode } = document.getElementById('problem')?.dataset ?? {};
    return {
      method,
      // The server rejects POST requests without the CSRF token of the session, so other sites
      // cannot run code or change grades on behalf of the student
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken,
        // The section that the page shows. The server rejects its runs and saves if the student
        // entered another one in another tab, so they do not go to the wrong section
        ...(sectionCode && { 'X-Section-Code': sectionCode }),
      },
      body: JSON.stringify(object),
    };
  }

  /// Return the milliseconds to wait for the answer of a run, from the data-run-timeout seconds
  static getRunTimeout() {
    const seconds = Number(document.getElementById('problem')?.dataset.runTimeout);
    return Number.isFinite(seconds) && seconds > 0 ? seconds * 1000 : DEFAULT_RUN_TIMEOUT;
  }

  /// Return the name of the problem from the loaded web page in browser
  static getName() {
    // Find DOM object <main id="problem" data-name="problem_name">
    const mainElement = document.getElementById('problem');
    // Return the value of data-name attribute
    return mainElement?.dataset.name;
  }

  loadTestCases() {
    console.assert(this.problem);
    // Each test case is a tab, and selecting one shows its parts in the box below the tabs
    const tabControl = document.querySelector('.test_cases tab-control');
    const { length } = tabControl.tabs;
    console.assert(length === this.problem.tests.length);
    // The change events of the editors of the panel also reach it, e.g. Firefox sends one when an
    // editor loses the focus after the user typed in it
    tabControl.addEventListener('change', ({ target, detail }) => target === tabControl
      && this.showTestCase(detail));
    // Make the last selected test case (in local storage) as the active one. localStorage can
    // be edited by anyone, and problems may have fewer test cases now, so check the index. A test
    // case of the user is selected again when they are loaded
    if (length > 0) {
      const index = parseInt(loadConfig('test') || '0', 10);
      this.activeTestCaseIndex = index >= 0 && index < length ? index : 0;
      this.showTestCase(this.activeTestCaseIndex);
      this.loadUserTests(index);
    } else {
      // Without test cases, the arguments and the input of the user are kept as the code is,
      // unless the user typed them while they were loaded
      const { editor: args } = document.getElementById('args');
      [['args', args], ['stdin', this.editors[1]]].forEach(async ([name, editor]) => {
        editor.onDidChangeModelContent(() => this.drafts.save(name, editor.getValue()));
        const text = await this.drafts.load(name);
        if (text !== null && !editor.getValue()) {
          editor.setValue(text);
        }
      });
    }
  }

  // Fetches the test cases of the user in their student repo, and keeps them as the saved ones
  // (savedTests), to tell whether the ones of the page changed. Returns them, or null if they
  // could not be fetched
  async loadSavedTests() {
    try {
      const url = pageUrl('/tests');
      const response = await fetch(url, { signal: AbortSignal.timeout(FETCH_TIMEOUT) });
      const tests = response.ok ? await response.json() : null;
      if (!Array.isArray(tests)) {
        throw new Error(`${url} answered ${response.status}`);
      }
      this.savedTests = testsJson(tests);
      return tests;
    } catch (error) {
      console.error(error);
      return null;
    }
  }

  // Loads the test cases that the user wrote from their student repo, and lets them add, edit, and
  // delete them, and selects the one at the index of its tab (selected), if any, unless the user
  // selected another one meanwhile. Only logged users have the buttons. If they cannot be loaded,
  // the buttons stay disabled, and runs do not send them, so the stored ones are kept
  async loadUserTests(selected) {
    const add = document.getElementById('add_test');
    if (!add) {
      return;
    }
    const shown = this.activeTestCaseIndex;
    const tests = await this.loadSavedTests();
    if (!tests) {
      return;
    }
    this.userTests = tests;
    // Editing the parts of a test case of the user changes it. The parts of the other test cases
    // are read only
    const { editor: args } = document.getElementById('args');
    [['args', args], ['stdin', this.editors[1]], ['stdout', this.editors[2]],
      ['stderr', this.editors[4]]].forEach(([part, editor]) => {
      editor.onDidChangeModelContent(() => {
        const test = this.userTests[this.activeTestCaseIndex - this.problem.tests.length];
        if (test) {
          test[part] = editor.getValue();
          this.updateUnsaved();
        }
      });
    });
    // After a run, the diffs take the place of the expected output and error, and the user edits
    // the ones of their test case in their left side (showTestCase() lets them), which go to the
    // editors of the expected output and error. Not when the page shows the result of a run in
    // them (a flush)
    [['output_diff', 2], ['error_diff', 4]].forEach(([id, index]) => {
      const expected = document.getElementById(id).editor.getOriginalEditor();
      expected.onDidChangeModelContent(({ isFlush }) => {
        if (!isFlush && this.activeTestCaseIndex >= this.problem.tests.length) {
          this.editors[index].setValue(expected.getValue());
        }
      });
    });
    // The field of the description edits the one of the selected test case of the user
    document.getElementById('test_description_field').addEventListener('input', ({ target }) => {
      const test = this.userTests[this.activeTestCaseIndex - this.problem.tests.length];
      if (test) {
        test.description = target.value;
        this.updateUnsaved();
      }
    });
    add.addEventListener('click', () => this.addUserTest());
    // A button of a test case that the problem requires adds one too, which takes its place, so
    // the new tab gets the focus
    const missing = document.querySelector('.test_cases .missing_tests');
    missing?.addEventListener('click', ({ target }) => {
      if (target.closest('button')) {
        this.addUserTest();
        document.querySelector('.test_cases tab-control').tabs[this.activeTestCaseIndex].focus();
      }
    });
    document.getElementById('delete_test').addEventListener('click', () => this.deleteUserTest());
    this.showUserTabs();
    const last = this.problem.tests.length + this.userTests.length - 1;
    if (selected >= this.problem.tests.length && selected <= last
      && this.activeTestCaseIndex === shown) {
      this.showTestCase(selected);
    }
  }

  // Adds an empty test case of the user after the others, and selects it
  addUserTest() {
    if (this.userTests.length >= this.maxUserTests()) {
      return;
    }
    this.userTests.push({
      args: '', stdin: '', stdout: '', stderr: '', description: '',
    });
    this.showUserTabs();
    this.showTestCase(this.problem.tests.length + this.userTests.length - 1);
    this.updateUnsaved();
  }

  // Deletes the selected test case of the user, after asking if any of its parts or its
  // description has text, and selects the next one, or else the one before it
  deleteUserTest() {
    const index = this.activeTestCaseIndex;
    const test = this.userTests[index - this.problem.tests.length];
    if (!test) {
      return;
    }
    const question = _('Do you want to delete the test case %(number)s? Its description, arguments, input, expected output, and expected error will be lost.', { number: index + 1 });
    const parts = [...TEST_PARTS, 'description'];
    // The native dialogs of the browser are enough for a simple confirmation
    // eslint-disable-next-line no-alert
    if (parts.some((part) => String(test[part] ?? '').trim()) && !window.confirm(question)) {
      return;
    }
    this.userTests.splice(index - this.problem.tests.length, 1);
    // The results of the last run go on matching their test cases
    this.result?.results.splice(index, 1);
    this.unjudged.splice(index, 1);
    const last = this.problem.tests.length + this.userTests.length - 1;
    this.activeTestCaseIndex = Math.min(index, last);
    this.showUserTabs();
    this.showTestCase(this.activeTestCaseIndex);
    this.updateUnsaved();
  }

  // Shows a tab for each test case of the user, after the ones of the problem, with the next
  // numbers, and a button for each one that the problem requires and they have not written yet
  showUserTabs() {
    const tabControl = document.querySelector('.test_cases tab-control');
    const list = tabControl.querySelector('[role="tablist"]');
    list.querySelectorAll('.mine').forEach((tab) => tab.remove());
    list.append(...this.userTests.map((test, index) => {
      const tab = document.createElement('button');
      tab.type = 'button';
      tab.className = 'mine';
      tab.textContent = String(this.problem.tests.length + index + 1);
      tab.title = _('My test case %(number)s', { number: index + 1 });
      return tab;
    }));
    tabControl.update();
    this.showMissingTests();
    if (this.result) {
      this.updateTestCases();
    }
    // The test cases of the user do not take the place of the ones of the problem
    document.getElementById('add_test').disabled = this.readOnly
      || this.userTests.length >= this.maxUserTests();
  }

  // Shows a button after the tabs for each test case that the problem requires of the user and
  // they have not written yet, with the next numbers. Each one adds a test case, as + does
  showMissingTests() {
    const group = document.querySelector('.test_cases .missing_tests');
    if (!group) {
      return;
    }
    const first = this.problem.tests.length + this.userTests.length + 1;
    const count = Math.max(this.problem.min_solution_tests - this.userTests.length, 0);
    group.replaceChildren(...Array.from({ length: count }, (empty, index) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = String(first + index);
      button.title = _('Required test case of mine: click to write it');
      return button;
    }));
    group.hidden = count === 0 || this.readOnly;
  }

  // Returns the most test cases that the user may write: the ones that the problem takes, up to
  // the limit of the judge, which is also the most inputs that they may run in a problem that
  // compares none (comparesUserTests())
  maxUserTests() {
    return Math.min(this.problem.max_solution_tests || Infinity, limit('maxSolutionTests'));
  }

  // True if the judge compares the outputs of the test cases of the user with the expected ones.
  // A problem with a max_solution_tests of 0 compares none: the user writes only their arguments
  // and input, and the server answers their stored ones without expected output nor error
  comparesUserTests() {
    return this.problem.max_solution_tests !== 0;
  }

  // True if the user edits the expected output and error of the test case at the index of its
  // tab: only the ones of the user, if the problem compares them
  editsExpected(index) {
    return index >= this.problem.tests.length && this.comparesUserTests() && !this.readOnly;
  }

  // Returns the test case of the problem or of the user at the index of its tab
  testAt(index) {
    return this.problem.tests[index] ?? this.userTests[index - this.problem.tests.length];
  }

  showTestCase(index) {
    console.assert(this.problem);
    console.assert(this.editors.length === 6);
    // First, so the parts of the test case of the user that were shown do not take its values
    this.activeTestCaseIndex = index;
    // Show the arguments, input, expected output, and expected error for this test case. The
    // server does not send the contents of hidden test cases
    const test = this.testAt(index);
    const hidden = test.hidden ? _('(hidden test case)') : '';
    const { editor: args } = document.getElementById('args');
    args.setValue(test.args || hidden);
    this.editors[1].setValue(test.stdin || hidden);
    this.editors[2].setValue(test.stdout || hidden);
    this.editors[4].setValue(test.stderr || hidden);
    // Only the test cases of the user can be edited or deleted, and their expected output and
    // error only if the problem compares them. The attributes of the editors make them editable,
    // and give the read-only ones the background of read-only fields
    const mine = index >= this.problem.tests.length;
    const expected = this.editsExpected(index);
    ['args', 'active_test_input'].forEach((id) => document.getElementById(id)
      .toggleAttribute('readonly', !mine || this.readOnly));
    ['active_test_expected_output', 'active_test_expected_error']
      .forEach((id) => document.getElementById(id).toggleAttribute('readonly', !expected));
    ['output_diff', 'error_diff']
      .forEach((id) => document.getElementById(id).toggleAttribute('original-editable', expected));
    const remove = document.getElementById('delete_test');
    if (remove) {
      remove.disabled = !mine || this.readOnly;
    }
    this.showDescription(index);
    this.showTestOutput(index);
    // Mark this test case as the selected tab, also when the page selects it
    document.querySelector('.test_cases tab-control').selectedIndex = index;
    saveConfig('test', `${index}`);
  }

  // Shows the description of the given test case before its parts, what it checks: the text of a
  // test case of the problem, also of a hidden one, only if it has one, and a field in the ones of
  // the user, which the next run saves with them. Written as text, never as HTML
  showDescription(index) {
    const row = document.querySelector('.test_editors > .test_description');
    if (!row) {
      return;
    }
    const mine = index >= this.problem.tests.length;
    const description = this.testAt(index).description ?? '';
    const [label, text, field] = ['label', '.text', 'input'].map((part) => row.querySelector(part));
    label.textContent = _('Test case %(number)s:', { number: index + 1 });
    text.textContent = mine ? '' : description;
    text.hidden = mine;
    field.value = mine ? description : '';
    field.hidden = !mine;
    field.readOnly = this.readOnly;
    row.hidden = !mine && !description;
  }

  // Shows the standard output and error of the given test case after a run
  showTestOutput(index) {
    if (this.result) {
      const test = this.result.results[index];
      // The backend does not send the output of hidden test cases
      const hidden = this.testAt(index).hidden ? _('(hidden test case)') : '';
      this.editors[3].setValue(test?.stdout || hidden);
      this.editors[5].setValue(test?.stderr || hidden);
      // The outputs of a test case that passed are the expected ones, unless their lines may come
      // in any order: the ones of the problem show the output of the user in both sides, so the
      // excerpt of the page, which may be cut elsewhere, does not look like a difference
      const mine = index >= this.problem.tests.length;
      const same = test?.status === Status.PASSED && !mine
        && this.problem.allow_indeterminism !== 'lines';
      // The diffs compare the expected output and error (left) with the ones of the user (right).
      // The backend trims both before comparing them, so a final newline is not a difference, and
      // an expected output or error of the user edited in the diff stays trimmed. An output that
      // the backend sent around its first difference comes with the same part of the expected
      // one, which the left side shows read only, both numbered from the line where they start
      [['output_diff', 2, 3, 'stdout_line', 'expected_stdout'],
        ['error_diff', 4, 5, 'stderr_line', 'expected_stderr']]
        .forEach(([id, expected, user, lineField, expectedField]) => {
          const diff = document.getElementById(id);
          const line = test?.[lineField] || 0;
          const output = this.editors[user].getValue().trim();
          const wanted = this.editors[expected].getValue().trim();
          const original = (line && test[expectedField]) || (same && wanted && output) || wanted;
          diff.toggleAttribute('original-editable', this.editsExpected(index) && !line);
          diff.editor.getOriginalEditor().setValue(original);
          diff.editor.getModifiedEditor().setValue(output);
          const lineNumbers = outputLineNumbers(line);
          [diff.editor.getOriginalEditor(), diff.editor.getModifiedEditor(), this.editors[user]]
            .forEach((editor) => editor.updateOptions({ lineNumbers }));
        });
      this.showParts(index);
      this.updateVerdict(index);
    }
  }

  // The files of the initial code of the problem for the language ({ name: code }, the main file
  // first), which start the solution. The server sends the default code of the language when the
  // problem has none, and an empty main file stands for initial code that is missing or invalid
  initialFiles(language) {
    return validFiles(this.problem.initial_code_for?.[language], language)
      ?? { [MAIN_FILES[language]]: '' };
  }

  async loadUserCode() {
    console.assert(this.problem);
    document.getElementById('languages').addEventListener('change', () => this.loadFiles());

    // Before Clear or Revert, keep a copy of the file, so Undo can bring it back after reloading.
    // Only if the code changed: the other listeners of the click ask the user, who may cancel
    ['clear_button', 'revert_button'].forEach((id) => {
      document.getElementById(id).addEventListener('click', () => {
        const language = ProblemManager.language();
        const file = this.selectedFile();
        const code = this.editors[0].getValue();
        setTimeout(async () => {
          if (this.editors[0].getValue() === code) {
            return;
          }
          const name = `backup:${language}`;
          // Only the backups of the files of the solution are kept, so they do not grow forever
          const stored = parseFiles(await this.drafts.load(name), language, false);
          const backups = Object.entries(stored ?? {}).filter(([path]) => this.files.has(path));
          this.drafts.save(name, JSON.stringify({ ...Object.fromEntries(backups), [file]: code }));
        });
      });
    });

    // The file goes back to its initial code: the main file to the main file of the initial code,
    // which the student may have renamed, the other files to the file of the initial code of the
    // same name, and the files that the initial code does not have to empty
    document.getElementById('revert_button').addEventListener('click', () => {
      // The native dialogs of the browser are enough for a simple confirmation
      // eslint-disable-next-line no-alert
      if (window.confirm(_('Do you want to revert to the initial code?'))) {
        // An edit instead of setValue(), so Undo can bring back the code that was replaced
        const editor = this.editors[0];
        const initial = this.initialFiles(ProblemManager.language());
        const file = this.selectedFile();
        const text = file === this.mainFile() ? Object.values(initial)[0] : initial[file] ?? '';
        editor.pushUndoStop();
        editor.executeEdits('revert', [{ range: editor.getModel().getFullModelRange(), text }]);
        editor.pushUndoStop();
      }
    });
    await this.loadFiles();
  }

  // Each language keeps its own files. Show the files saved for the chosen language, or else the
  // files of its initial code. The copies from before the last Clear or Revert go first, as
  // older steps in the history, so Undo brings them back after reloading. The language server of
  // the old language closes first, so it never gets the new files, and the new one gets them
  async loadFiles() {
    const language = ProblemManager.language();
    saveConfig('language', language);
    this.languageClient?.close();
    this.languageClient = null;
    // The current files that the slider keeps while it shows a version are of the old language
    this.currentFiles = null;
    const [stored, backups] = await Promise.all([`files:${language}`, `backup:${language}`]
      .map((name) => this.drafts.load(name)));
    // The user may have chosen another language while waiting, which loads its own files
    if (language !== ProblemManager.language()) {
      return;
    }
    const draft = parseDraft(stored, language);
    const files = draft?.files ?? this.initialFiles(language);
    this.knownVersion = draft?.version ?? null;
    this.editTime = draft?.time ?? null;
    this.savedFiles = undefined;
    this.viewStates.clear();
    // The backups are not the current code, so they must not be saved as such
    this.showStoredCode(() => this.showFiles(files, parseFiles(backups, language, false) ?? {}));
    if (LanguageClient.supports(language) && !this.readOnly) {
      const message = { action: 'lang_server', language }; // Message object
      const getKey = () => ProblemManager.sendJson(message, FETCH_TIMEOUT);
      this.languageClient = new LanguageClient(this.editors[0], language, getKey);
      this.languageClient.start();
    }
    // The server may have a newer version of the files, saved in another computer
    this.loadVersions(true);
  }

  // The slider of the toolbar shows the versions of the solution that the runs and saves stored,
  // and at its end, the code in the editor. Editing a version makes it the code in the editor,
  // which the next run or save stores as a new version. Only logged users have versions, which
  // loadFiles() fetches for each language
  setupVersions() {
    const slider = document.getElementById('version');
    slider?.addEventListener('input', () => this.showVersion(Number(slider.value)));
  }

  // Fetch the versions of the solution in the chosen language, and put the slider at its end. If
  // latest, the editor shows the last version when it is newer than the files of this browser
  // (serverIsNewer()), e.g. saved in another computer, also after the user typed while it was
  // fetched, as typing makes the files newer
  async loadVersions(latest = false) {
    const slider = document.getElementById('version');
    if (!slider) {
      return;
    }
    const language = ProblemManager.language();
    let versions = null;
    try {
      const url = pageUrl('/versions', { language });
      const response = await fetch(url, { signal: AbortSignal.timeout(FETCH_TIMEOUT) });
      versions = response.ok ? await response.json() : null;
    } catch (error) {
      // Without versions the slider is hidden, and the rest of the page works
      console.error(error);
    }
    // The user may have chosen another language while waiting
    if (language !== ProblemManager.language()) {
      return;
    }
    this.versions = Array.isArray(versions) ? versions : [];
    slider.max = String(this.versions.length);
    slider.closest('.version_slider').hidden = this.versions.length === 0;
    // The user may have moved the slider to a version while waiting
    this.showCurrentFiles();
    if (!Array.isArray(versions)) {
      return;
    }
    const last = this.versions.at(-1);
    const { editTime } = this;
    const files = last ? await this.fetchVersion(language, last[0]) : null;
    if (language !== ProblemManager.language() || (last && files === null)) {
      return;
    }
    this.savedFiles = files;
    // Typing while waiting makes the files of this browser newer, whatever the clock says. The user
    // may also have moved the slider. A file name that the user is writing wins too: showing the
    // version would remove its field
    if (latest && last && this.serverIsNewer(last) && this.editTime === editTime
      && this.currentFiles === null && !this.finishFileName) {
      this.showLatestVersion(files, last);
    }
    this.updateUnsaved();
  }

  // Returns whether the version of the server ([commit, time in seconds], the last one) is newer
  // than the files of this browser: it has no draft of them, or this browser did not know that
  // version when it wrote them, and their last edit was before it. A run or save of this page
  // makes the browser know its version, so the clock of this computer, which may differ from the
  // one of the server, only decides between edits in two computers
  serverIsNewer([commit, seconds]) {
    return this.editTime === null
      || (commit !== this.knownVersion && seconds * 1000 > this.editTime);
  }

  // Shows the files ({ name: code }) of the last version of the server ([commit, time in
  // seconds]) instead of the files of this browser, which stay as the previous step of the Undo
  // history of each file, also after reloading the page (as the copies before Clear or Revert),
  // and tells it next to the Save button, if they differ
  async showLatestVersion(files, [commit, seconds]) {
    const language = ProblemManager.language();
    const local = this.getFiles();
    this.knownVersion = commit;
    this.showStoredCode(() => this.showFiles(files));
    // Without a draft, the browser had only the initial code. With one, it keeps the version that
    // it knows now, so the next reload does not take it again
    if (this.editTime === null) {
      return;
    }
    this.saveDraft(files);
    if (JSON.stringify(local) === JSON.stringify(files)) {
      return;
    }
    // Only the copies of the files of the solution are kept, as the ones of Clear and Revert
    const name = `backup:${language}`;
    const stored = parseFiles(await this.drafts.load(name), language, false) ?? {};
    const backups = Object.entries({ ...stored, ...local })
      .filter(([file]) => Object.hasOwn(files, file));
    if (backups.length > 0) {
      this.drafts.save(name, JSON.stringify(Object.fromEntries(backups)));
    }
    const time = new Date(seconds * 1000).toLocaleString(document.documentElement.lang, {
      day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit',
    });
    this.showSaveStatus(_('Loaded your latest version, of %(time)s. Undo brings back the code that this browser had', { time }), 'info');
  }

  // After a run or save of this page, which may have stored the files as a new version, the
  // browser knows the last version of the solution in the given language, the one that it ran or
  // saved, and keeps it with its files, so a reload does not take them from the server again
  async knowLastVersion(language) {
    await Promise.all([this.loadVersions(), this.loadSavedTests()]);
    const last = this.versions.at(-1);
    if (last && language === ProblemManager.language()) {
      [this.knownVersion] = last;
      this.saveDraft(this.currentFiles ?? this.getFiles());
    }
  }

  // Return the files of the version of the given commit ({ name: code }), or null if they could
  // not be fetched
  async fetchVersion(language, commit) {
    const key = `${language}:${commit}`;
    if (!this.versionFiles.has(key)) {
      try {
        const url = pageUrl(`/versions/${commit}`, { language });
        const response = await fetch(url, { signal: AbortSignal.timeout(FETCH_TIMEOUT) });
        const files = response.ok ? parseFiles(await response.text(), language) : null;
        if (!files) {
          return null;
        }
        this.versionFiles.set(key, files);
      } catch (error) {
        console.error(error);
        return null;
      }
    }
    return this.versionFiles.get(key);
  }

  // Show the files of the version at the index, or the current files at the end of the slider.
  // The files keep their Undo history (see showFiles()), and the scroll and the cursor stay
  // where they were
  async showVersion(index) {
    const editor = this.editors[0];
    let files = this.currentFiles;
    if (index < this.versions.length) {
      files = await this.fetchVersion(ProblemManager.language(), this.versions[index][0]);
      // The slider may have moved on while waiting
      if (files === null || index !== Number(document.getElementById('version').value)) {
        return;
      }
      this.currentFiles ??= this.getFiles();
    } else {
      this.currentFiles = null;
    }
    if (files !== null) {
      const view = editor.saveViewState();
      this.showStoredCode(() => this.showFiles(files));
      editor.restoreViewState(view);
    }
    this.updateVersionName();
  }

  // Move the slider to its end, and show the current files again if it showed a version. A
  // version still on its way is not shown then, because the slider is not on it anymore
  showCurrentFiles() {
    const slider = document.getElementById('version');
    if (slider) {
      slider.value = slider.max;
      this.showVersion(this.versions.length);
    }
  }

  // Name the position of the slider: the number and time of a version, e.g. "2 of 5, 11/13, 04:24
  // PM", or the code in the editor
  updateVersionName() {
    const index = Number(document.getElementById('version').value);
    const name = document.getElementById('version_name');
    if (index < this.versions.length) {
      const date = new Date(this.versions[index][1] * 1000);
      const time = date.toLocaleString(document.documentElement.lang, {
        day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit',
      });
      const values = { number: index + 1, count: this.versions.length, time };
      name.textContent = _('%(number)s of %(count)s, %(time)s', values);
    } else {
      name.textContent = _('Current code');
    }
  }

  setupRunEnvironment() {
    console.assert(this.editors.length > 0);
    // When the Run button is pressed, if the user is logged in
    this.runButton?.addEventListener('click', async () => {
      await this.runSolution();
    });
    this.saveButton?.addEventListener('click', () => this.saveSolution());
    // Ctrl+S (Cmd+S in macOS) saves, as in the editors of IDEs, instead of the dialog of the
    // browser that saves the page. In the capture phase, so the code editor does not take it
    if (this.saveButton) {
      document.addEventListener('keydown', (event) => {
        if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey
          && event.key.toLowerCase() === 's') {
          event.preventDefault();
          this.saveSolution();
        }
      }, { capture: true });
    }
    // site.js checks the connection with the judge. It may have checked it before this page was
    // ready, so the last known state is read from its attribute
    const knownStatus = document.getElementById('backend_status')?.dataset.status;
    this.setOnline(knownStatus !== 'offline');
    window.addEventListener(STATUS_EVENT, (event) => this.setOnline(event.detail.online));
  }

  // Show or hide the connection error, and enable or disable the Run button. Saves do not need the
  // judge, so the Save button stays
  setOnline(online) {
    this.online = online;
    document.getElementById('connection_error').hidden = online;
    this.updateButtons();
  }

  // Returns why the judge would reject a run of the files with the input and the arguments, in the
  // language of the user, or an empty text if it accepts it: each file, the input, the arguments,
  // and each part of a test case of the user have up to limit('maxSolutionFileSize') bytes, and
  // all of them limit('maxSolutionSize') together, as the student repo keeps them
  solutionError(files, stdin, args) {
    const fileSize = limit('maxSolutionFileSize');
    const formatted = { size: formatBytes(fileSize) };
    const long = Object.entries(files).find(([, code]) => utf8Size(code) > fileSize);
    if (long) {
      return _('The file %(name)s is too long: at most %(size)s', { ...formatted, name: long[0] });
    }
    if (utf8Size(stdin) > fileSize || utf8Size(args) > fileSize) {
      return _('The input and the arguments are too long: at most %(size)s each', formatted);
    }
    const tests = this.userTests ?? [];
    if (tests.length > this.maxUserTests()) {
      return _('This problem takes at most %(count)s test cases of yours: delete some', { count: this.maxUserTests() });
    }
    const index = tests.findIndex((test) => TEST_PARTS
      .some((part) => utf8Size(test[part] ?? '') > fileSize));
    if (index >= 0) {
      return _('My test case %(number)s is too long: at most %(size)s of arguments, input, expected output, or expected error', { ...formatted, number: index + 1 });
    }
    const texts = [...Object.values(files), stdin, args,
      ...tests.flatMap((test) => TEST_PARTS.map((part) => test[part] ?? ''))];
    const size = texts.reduce((sum, text) => sum + utf8Size(text), 0);
    if (size > limit('maxSolutionSize')) {
      return _('The solution, its input, and my test cases are too long: at most %(size)s together', { size: formatBytes(limit('maxSolutionSize')) });
    }
    return '';
  }

  // The Run button is enabled only if there is code to run, no run nor save is waiting for its
  // answer, and the judge can be reached. The Save button too, but it does not need the judge.
  // Both commit to the same branch of the student repo, so they never wait at the same time
  updateButtons() {
    const hasCode = [...this.files.values()].some((model) => model.getValue().trim().length > 0);
    const busy = this.running || this.saving;
    if (this.runButton) {
      this.runButton.disabled = busy || !this.online || !hasCode || this.readOnly;
      this.runButton.querySelector('.label').textContent = this.running ? _('Running') : _('Run');
    }
    if (this.saveButton) {
      this.saveButton.disabled = busy || !hasCode || this.readOnly;
    }
    this.updateUnsaved();
  }

  // Returns whether the user changed the solution in the chosen language or their test cases
  // since the last version in their student repo: the files in the editor differ from the ones of
  // that version (or from the initial code if there is none), or the test cases from the stored
  // ones. False while they are not known, and when they cannot be saved: in the review of a
  // student, and after the deadline
  hasUnsavedChanges() {
    if (!this.saveButton || this.savedFiles === undefined || this.readOnly) {
      return false;
    }
    const saved = this.savedFiles ?? this.initialFiles(ProblemManager.language());
    const files = this.currentFiles ?? this.getFiles();
    return JSON.stringify(files) !== JSON.stringify(saved)
      || (this.savedTests !== null && this.userTests !== null
        && testsJson(this.userTests) !== this.savedTests);
  }

  // Marks the Save button while the solution has unsaved changes (data-unsaved), and names them
  updateUnsaved() {
    const button = this.saveButton;
    if (!button) {
      return;
    }
    const unsaved = this.hasUnsavedChanges();
    if (button.dataset.unsaved !== String(unsaved)) {
      button.dataset.unsaved = String(unsaved);
      button.title = unsaved ? _('Save my unsaved changes without running them (Ctrl+S)')
        : _('Save my solution without running it (Ctrl+S)');
      button.ariaLabel = unsaved ? _('Save my unsaved changes without running them')
        : _('Save my solution without running it');
    }
  }

  // Leaving the page with unsaved changes asks first, so the student does not believe that they
  // lost their work, e.g. when they go on in another computer: a link of the site opens a dialog
  // that saves them, leaves without saving them (they stay in this browser), or stays. So does the
  // logout of the header, but it deletes them from this browser. Browsers allow only their own
  // question for the rest (reload, close, back, another address)
  setupLeaving() {
    const dialog = document.getElementById('unsaved_dialog');
    if (!this.saveButton || !dialog) {
      return;
    }
    window.addEventListener('beforeunload', (event) => {
      if (!this.leaving && this.hasUnsavedChanges()) {
        event.preventDefault();
      }
    });
    // What the user was doing, done after they choose to leave
    let leave = null;
    const ask = (event, isLogout, action) => {
      event.preventDefault();
      leave = action;
      dialog.querySelector('.link_warning').hidden = isLogout;
      dialog.querySelector('.logout_warning').hidden = !isLogout;
      dialog.returnValue = '';
      dialog.showModal();
    };
    document.querySelector('.site_header .logout').addEventListener('submit', (event) => {
      if (this.hasUnsavedChanges()) {
        // submit() of a form does not ask again
        ask(event, true, () => event.target.submit());
      }
    });
    document.addEventListener('click', (event) => {
      const link = event.target.closest?.('a[href]');
      if (!link || event.defaultPrevented || this.leaving || !ProblemManager.leavesPage(link, event)
        || !this.hasUnsavedChanges()) {
        return;
      }
      ask(event, false, () => window.location.assign(link.href));
    });
    dialog.addEventListener('close', async () => {
      const choice = dialog.returnValue;
      if (choice === 'discard' || (choice === 'save' && await this.saveSolution())) {
        this.leaving = true;
        leave();
      }
    });
  }

  // Returns whether the click on the link goes to another page in this tab: not to another tab
  // or window (target, or a key that opens one), a download, or a part of this page
  static leavesPage(link, event) {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey
      || (link.target && link.target !== '_self') || link.hasAttribute('download')) {
      return false;
    }
    const url = new URL(link.href, window.location.href);
    const here = new URL(window.location.href);
    return !(url.hash && url.origin === here.origin && url.pathname === here.pathname
      && url.search === here.search);
  }

  // Save the code and the test cases of the user in their student repo without running them, as
  // a new version of the slider, so they go on in another computer. Nothing is judged nor graded,
  // and the diagnostics and results of the last run stay. The result goes next to the button
  async saveSolution() {
    // Ctrl+S also arrives while the button is disabled
    if (!this.saveButton || this.saveButton.disabled) {
      return false;
    }
    const files = this.getFiles();
    // The server rejects them, so the student is told here, in their language
    const invalid = this.solutionError(files, '', '');
    if (invalid) {
      this.showSaveStatus(invalid, 'error');
      return false;
    }
    // Saving a version of the slider makes it the code in the editor, as running it does
    if (this.currentFiles !== null) {
      this.saveFiles();
    }
    this.saving = true;
    this.updateButtons();
    this.showSaveStatus(_('Saving'));
    const language = ProblemManager.language();
    try {
      const { saved } = await ProblemManager.sendJson({
        action: 'save',
        language,
        files,
        // Not sent until they are loaded, so the server keeps the stored ones
        tests: this.userTests ?? undefined,
      }, FETCH_TIMEOUT);
      this.showSaveStatus(saved ? _('Saved') : _('No changes to save'), 'success');
      // The save stored a version if the code was new. Loading them puts the slider at its end,
      // and makes the saved files the ones of the last version, before the page leaves
      await this.knowLastVersion(language);
      return true;
    } catch (error) {
      // E.g. the network failed, the session expired, or the student repo is full
      console.error(error);
      this.showSaveStatus(_('Not saved: %(error)s', { error: error.message }), 'error');
      return false;
    } finally {
      this.saving = false;
      this.updateButtons();
    }
  }

  // Show the state or the result of a save next to the Save button: a success for a while, an
  // error or information until the next save (status: success, error, or info, none while it is
  // waiting). A review has no Save button
  showSaveStatus(text, status = '') {
    const output = document.getElementById('save_status');
    if (!output) {
      return;
    }
    output.textContent = text;
    output.dataset.status = status;
    clearTimeout(this.saveStatusTimer);
    if (status === 'success') {
      this.saveStatusTimer = setTimeout(() => { output.textContent = ''; }, SAVE_STATUS_TIME);
    }
  }

  async runSolution() {
    const language = ProblemManager.language();
    const files = this.getFiles();
    // Problems without test cases run the code with the input and arguments of the user
    const custom = this.problem.tests.length === 0;
    const stdin = custom ? this.editors[1].getValue() : '';
    const args = custom ? quoteLines(document.getElementById('args').editor.getValue()) : '';
    // The judge rejects them, so the student is told here, in their language
    const invalid = this.solutionError(files, stdin, args);
    if (invalid) {
      this.updateCompileOutput(invalid);
      return;
    }
    // Running a version of the slider makes it the code in the editor, as editing it does, so the
    // editor, the slider, and the files saved in this browser stay the same after the run
    if (this.currentFiles !== null) {
      this.saveFiles();
    }
    // Disable the Run button while the backend is running the code
    this.running = true;
    this.updateButtons();
    // The backend only runs the test cases of the user without an expected output nor error
    const unjudged = [...this.problem.tests.map(() => false),
      ...(this.userTests ?? []).map((test) => !(test.stdout || test.stderr))];
    try {
      // Send the code to the backend and wait the result
      this.result = new ExecutionResult(await ProblemManager.sendJson({
        action: 'run',
        language,
        files,
        stdin,
        args,
        // Not sent until they are loaded, so the server keeps the stored ones
        tests: this.userTests ?? undefined,
      }, ProblemManager.getRunTimeout()));
      this.unjudged = unjudged;
      this.runLanguage = language;
      // The slider may have moved to a version during the run, and it goes to its end, so the
      // current files come back. They come back first, so the diagnostics of the run are placed
      // on their lines: replacing the code would remove them
      this.showCurrentFiles();
      // The result has been received, update the test cases
      this.updateResult();
      // The run saved a version if the code or the test cases were new
      this.knowLastVersion(language);
    } catch (error) {
      // E.g. the network or the judge failed, or the session expired: show it as a diagnostic
      console.error(error);
      this.updateCompileOutput(_('Could not run the solution: %(error)s', { error: error.message }));
      // The output of the last run would look like the output of the input that the user changed
      if (custom) {
        this.editors[3].setValue('');
        this.editors[5].setValue('');
        document.getElementById('test_verdict').textContent = '';
      }
      // site.js checks the connection now, and disables Run until it is restored if it is lost
      if (error instanceof ConnectionError) {
        window.dispatchEvent(new Event(CHECK_EVENT));
      }
    } finally {
      // Enable the Run button again, even if the run failed, unless the connection is lost
      this.running = false;
      this.updateButtons();
    }
  }

  updateResult() {
    console.assert(this.result);
    console.dir(this.result);
    this.updateStatistics();
    this.updateCompileOutput();
    this.updateTestCases();
    this.updateVerdict(this.activeTestCaseIndex);
  }

  // Updates the count of passed test cases and count of points after a run
  updateStatistics() {
    console.assert(this.result);

    // The results of the test cases of the user come after the ones of the problem, and are not
    // graded
    const results = this.result.results.slice(0, this.problem.tests.length);
    const passed = results.filter((test) => test.status === Status.PASSED).length;
    const passedTestElement = document.getElementById('passed_test_count');
    console.assert(passedTestElement);
    passedTestElement.textContent = String(passed);

    const totalTestCount = document.getElementById('total_test_count');
    console.assert(totalTestCount);
    totalTestCount.textContent = String(results.length);
    const score = results.length > 0 ? Math.round((100.0 * passed) / results.length) : 0;
    console.log(`${this.problem.name} := ${score}`);
    console.dir(this.problem);

    // The test cases that the problem requires of the user earn points too
    const { credit } = this.requiredTestsOfRun();
    const creditElement = document.getElementById('solution_test_credit');
    if (creditElement) {
      creditElement.textContent = String(credit);
    }
    const points = this.result.points + credit * this.problem.solution_test_points;
    const totalPointsElement = document.getElementById('user_points');
    console.assert(totalPointsElement);
    totalPointsElement.textContent = String(Math.round(points * 100) / 100);
    // The score takes the place of the hint to press Run. Runs with the input of the user
    // (problems without test cases) are not graded, so they keep the hint
    if (this.problem.tests.length > 0) {
      document.getElementById('score').hidden = false;
      document.getElementById('run_hint').hidden = true;
    }
    this.updateGrade(points);
  }

  // Returns the test cases of the user for the ones that the problem requires, with the results
  // of the last run, which come after the ones of the test cases of the problem (requiredTests())
  requiredTestsOfRun() {
    const userResults = this.result.results.slice(this.problem.tests.length);
    return requiredTests(this.problem, this.userTests ?? [], userResults);
  }

  // Shows the grade of the user in the problem after a run that earned the given points, as the
  // course page shows it: the percentage of the points of the problem, from 0 to 100 and with two
  // decimals as the server stores it (ProblemController.grade()), rounded half up, in the color of
  // its level, which is complete only without decimals below 100. Problems whose points are not
  // more than 0 have no grade. A review keeps the grade of the student: the runs of the professor
  // are not graded. In the version of a section that the professor chose, only the runs in the
  // languages that the last version judges the same change their grade (data-graded-languages)
  updateGrade(points) {
    const element = document.getElementById('grade');
    const total = this.problem.calculateTotalPoints();
    if (!element || total <= 0 || isReview()) {
      return;
    }
    const { gradedLanguages } = element.dataset;
    if (gradedLanguages && !JSON.parse(gradedLanguages).includes(this.runLanguage)) {
      return;
    }
    const grade = Math.round(Math.min(Math.max((100 * points) / total, 0), 100) * 100) / 100;
    const oldLevel = element.dataset.gradeLevel;
    showGrade(element, grade, { suffix: '%' });
    element.hidden = false;
    if (element.dataset.gradeLevel !== oldLevel) {
      // The header counts the deadlines of what the user has not passed
      window.dispatchEvent(new CustomEvent(GRADED_EVENT));
    }
  }

  // Shows the diagnostics of the judge and the compiler (warnings or errors), if any
  updateCompileOutput(message = null) {
    // The compiler output text
    let compileOutput = message;
    // If no message was provided, get the message of the judge for the whole run (e.g. a missing
    // word in the code, linter errors, or the total time limit), the compiler output, and what
    // the test cases that the problem requires of the user lack
    if (message === null && this.result) {
      compileOutput = [this.result.message, this.result.compile_output, this.requiredTestsMessage()]
        .filter((text) => text).join('\n\n');
    }
    // Without diagnostics, the code editor underlines nothing
    this.showDiagnostics(compileOutput || '');
    // If there is a diagnostic, show it
    if (compileOutput && compileOutput.length > 0) {
      showElement('diagnostics_wrapper');
    } else {
      hideElement('diagnostics_wrapper');
    }
  }

  // Returns the message about the test cases that the problem requires of the user after a run, if
  // they did not earn all their points: how many are missing, and of the ones that the user wrote,
  // how many do not count, and how many failed (only if the solution ran: a compiler error is
  // the message then). Otherwise null. The texts take the count after a colon, so they read the
  // same for one and for many
  requiredTestsMessage() {
    const required = this.problem.min_solution_tests;
    if (required <= 0 || !this.userTests) {
      return null;
    }
    const {
      reasons, counted, failed, credit,
    } = this.requiredTestsOfRun();
    if (credit >= required) {
      return null;
    }
    const lines = [];
    if (counted < required) {
      lines.push(_('Required test cases of yours that are missing: %(missing)s of %(required)s', { missing: required - counted, required }));
      lines.push(_('Each one needs its expected output or error, and an input different from the visible test cases and from your other ones'));
      const ignored = reasons.filter((reason) => reason !== null).length;
      if (ignored > 0) {
        lines.push(_('Test cases of yours that do not count: %(count)s. Select them to see why', { count: ignored }));
      }
    }
    if (failed > 0 && this.result.results.length > 0) {
      const points = Math.round(this.problem.solution_test_points * 100) / 100;
      lines.push(_('Test cases of yours that failed: %(count)s. Your solution must pass them, and each one takes off %(points)s points', { count: failed, points }));
    }
    return lines.join('\n');
  }

  // Shows the text of the diagnostics. Its lines about a line of a file of the solution are
  // buttons that go to that line, and the code editor underlines them
  showDiagnostics(text) {
    const diagnostics = [];
    const lines = text.split('\n');
    const nodes = lines.flatMap((line, index) => {
      const diagnostic = ProblemManager.parseDiagnostic(line, lines.slice(index + 1));
      const model = this.files.get(diagnostic?.file);
      // Line 0 of cpplint is about the whole file, e.g. a missing copyright
      if (!model || diagnostic.line < 1) {
        return [line, '\n'];
      }
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.index = diagnostics.length;
      button.dataset.file = diagnostic.file;
      button.textContent = line;
      diagnostics.push({ ...diagnostic, model });
      return [button, '\n'];
    });
    // The last line break is not needed
    nodes.pop();
    document.getElementById('diagnostics').replaceChildren(...nodes);
    document.getElementById('code_editor').showDiagnostics(diagnostics);
  }

  // Return the diagnostic {file, line, column, severity, message} of a line of the compiler, the
  // linker, the linter, Python, or alecci about a line of a file, or null. The following lines
  // carry the message of Python
  static parseDiagnostic(line, nextLines) {
    const match = line.match(DIAGNOSTIC);
    if (match) {
      const [, file, row, column, section, severity, message] = match;
      // Without a severity, a line of the linker is an error, one of gcc with a column gives the
      // context of another, e.g. "required from here", and one of cpplint is a warning of style
      return {
        file,
        line: Number(row),
        column: Number(column) || 0,
        severity: severity || (section && 'error') || (column && 'note') || 'warning',
        message,
      };
    }
    const python = line.match(PYTHON_DIAGNOSTIC);
    if (python) {
      return {
        file: python[1],
        line: Number(python[2]),
        column: 0,
        severity: 'error',
        message: nextLines.find((next) => PYTHON_ERROR.test(next)) || line.trim(),
      };
    }
    const alecci = line.match(ALECCI_DIAGNOSTIC);
    if (alecci) {
      const [, file, severity, message, row] = alecci;
      return {
        file,
        line: Number(row),
        column: 0,
        severity,
        message,
      };
    }
    return null;
  }

  // Updates the test cases buttons after a run
  updateTestCases() {
    // Update the test case handlers (buttons) to show if passed or failed
    const buttons = document.querySelectorAll('.test_cases [role="tab"]');
    console.assert(this.result);
    for (let index = 0; index < buttons.length; index += 1) {
      const test = index < this.result.results.length ? this.result.results[index] : null;
      const button = buttons[index];
      if (test === null) {
        // No status for the button, possible compilation error, no test case were run
        delete button.dataset.status;
      } else if (test.status !== Status.PASSED) {
        button.dataset.status = 'failed';
      } else {
        // A test case that only ran did not pass: nothing was compared
        button.dataset.status = this.unjudged[index] ? 'ran' : 'passed';
      }
      // Updates the standard output/error of the selected test case
      this.showTestOutput(this.activeTestCaseIndex);
    }
    // Problems without test cases show the output of the run with the input of the user
    if (this.problem.tests.length === 0) {
      this.editors[3].setValue(this.result.results[0]?.stdout || '');
      this.editors[5].setValue(this.result.results[0]?.stderr || '');
    }
  }

  // Shows or updates the verdict message
  updateVerdict(index) {
    // The DOM element where the verdict will be shown
    const verdictElement = document.getElementById('test_verdict');
    console.assert(verdictElement);
    // The verdict text for the active test case
    let verdict = null;
    console.assert(this.result);
    // Compiler output should be identical for each test case, we take the first one
    if (this.result && index < this.result.results.length) {
      const test = this.result.results[index];
      // console.dir(test);
      const { status } = test;
      // Runs with the input of the user (problems without test cases) are not judged: they have
      // no verdict, only the message of a failure
      const judged = this.problem.tests.length > 0;
      const number = index + 1;
      // A test case of the user that only ran has no verdict, unless it failed
      let heading = _('Test case %(number)s verdict: %(status)s', { number, status });
      if (this.unjudged[index] && status === Status.PASSED) {
        heading = this.comparesUserTests()
          ? _('Test case %(number)s ran without comparing its outputs: write its expected output or error to compare them', { number })
          : _('Test case %(number)s ran: this problem does not compare the outputs of your test cases', { number });
      }
      verdict = [judged && heading, test.message].filter((text) => text).join(': ');
      const seconds = test.wall_time.toFixed(3);
      verdict += verdict ? _('. It took %(seconds)s s', { seconds }) : _('It took %(seconds)s s', { seconds });
      if (test.cpu_time) {
        // CPU time adds up all threads, so it is longer than the wall time in parallel code
        verdict += _(' (CPU %(seconds)s s)', { seconds: test.cpu_time.toFixed(3) });
      }
      if (test.memory) {
        verdict += _(', %(memory)s of memory', { memory: formatBytes(test.memory) });
      }
      if (test.thread_count) {
        verdict += _(', %(count)s secondary threads', { count: test.thread_count });
      }
      if (test.exit_code) {
        verdict += _(', and exited with code %(code)s', { code: test.exit_code });
      }
      const reason = this.uncountedReason(index);
      if (reason) {
        verdict += `. ${reason}`;
      }
    }
    // If there is output text, show it
    if (verdict && verdict.length > 0) {
      verdictElement.textContent = verdict;
    } else {
      verdictElement.textContent = '';
    }
  }

  // Returns why the test case at the index of its tab does not count for the ones that the problem
  // requires of the user, or null if it counts, if the user did not write it, or if the problem
  // requires none
  uncountedReason(index) {
    const position = index - this.problem.tests.length;
    if (position < 0 || this.problem.min_solution_tests <= 0 || !this.userTests) {
      return null;
    }
    const reason = this.requiredTestsOfRun().reasons[position];
    if (reason === 'output') {
      return _('It does not count for the required test cases: it has no expected output nor error');
    }
    if (typeof reason === 'number') {
      return _('It does not count for the required test cases: it repeats the input of test case %(number)s', { number: reason });
    }
    return null;
  }
}

// Not on the load event: the page may load while i18n.js waits for the translations, and then this
// listener would never run. base.html puts this module at the end of the body, after the elements
ProblemManager.main();
