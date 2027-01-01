import _ from '../i18n.js';
import { columnResizer, setupResizers, tellWidth } from '../column-resizer.js';
import {
  fold, keepWidth, searchTerms, setupPageFilter,
} from '../filter.js';
import { dateText } from '../material-dates.js';
import TableColumns from '../table-columns.js';
import {
  gradeText, showGrade, someAttempted, weightedProgress,
} from '../progress.js';
import transposeButton from '../transpose-button.js';
import fitFrame from '../wide-frame.js';

// Kinds of contents whose grades link to the review of the student (student_review.py), where the
// professor sees their solution or their answers
const REVIEWED_TYPES = ['problem', 'page'];
// Fragment of the URL of the page of a student (student-concepts.js) that names a concept to
// assess, which its code follows, and the one that names a task to grade (task-grades.js), which
// the id of its component and its number follow
const CONCEPT_FRAGMENT = 'concept=';
const TASK_FRAGMENT = 'task=';
// Milliseconds to wait for a new assessment before going to the page of its student
const ASSESS_TIMEOUT = 10000;

// The URL of the row of the concept of the code in the page of a student, of the given URL
function conceptUrl(studentUrl, code) {
  return `${studentUrl}#${CONCEPT_FRAGMENT}${encodeURIComponent(code)}`;
}

// Kinds of the items of the tables of the page of a section besides its students
// (section_progress.py), by the data-kind of their table: the exercises of its version of the
// course, numbered as the course page, in its units (its sections), weighed by their weights, whose
// grades link to the reviews of the students; and the concepts of its concept map, by their code,
// in its topics, weighed by their weight, whose achievements link to their rows in the pages of
// the students, whose empty cells open a new assessment there (assess), and which list the
// problems and pages of the course that cover each one (materials); and the components of
// tasks of its assessment scheme (#229), weighed by their weights, and their tasks, whose scores
// link to their rows in the pages of the students, and of which only the best ones of each student
// count (best), the others crossed out, and the components of its nested schemes inside the ones
// that they break down, whose grades weigh them by their weights. Each kind has the field that a
// word of the search names before a colon to filter only its items (e.g. exercise:2.3,
// concept:loop, or task:3.2), as
// student does for the students, the type of its units, the key, weight, labels, and number of
// best items that count of each item (read()), the URL of the link of the grade of a student in an
// item that is not a unit (gradeUrl(), null for none), and the texts of the summary headers and of
// the button that transposes the table. The courses are the ones of a study plan in the page of an
// academic unit (admin/plan-progress.js), in its terms, weighed by their credits
const KINDS = {
  exercises: {
    field: 'exercise',
    unitType: 'section',
    read: ({
      number, title, name, weight,
    }) => ({
      key: name, weight, short: String(number), long: `${number} ${title}`,
    }),
    gradeUrl: (studentUrl, { type, name }) => (REVIEWED_TYPES.includes(type)
      ? `${studentUrl}/${type}/${encodeURIComponent(name)}` : null),
    assess: false,
    total: _('Progress'),
    totalTitle: _('Progress of each student in the course: the average of its exercises, weighed by the weight or the points of each one'),
    averageTitle: _('Average of the students who attempted each exercise'),
    itemsInRows: _('Show the exercises in the rows'),
  },
  concepts: {
    field: 'concept',
    unitType: 'topic',
    read: ({ code, title, weight }) => ({
      key: code, weight, short: String(code), long: String(title || code),
    }),
    gradeUrl: (studentUrl, { name }) => conceptUrl(studentUrl, name),
    assess: true,
    materials: true,
    total: _('Grade'),
    totalTitle: _('Grade of each student in the concepts: the achievement of every concept of the course, weighed by its weight'),
    averageTitle: _('Average of the students assessed in each concept'),
    itemsInRows: _('Show the concepts in the rows'),
  },
  others: {
    field: 'task',
    unitType: 'component',
    read: ({
      type, number, title, name, weight, counted,
    }) => ({
      key: name,
      weight: type === 'component' ? weight : 1,
      short: String(number),
      long: `${number} ${title}`,
      counted,
    }),
    gradeUrl: (studentUrl, { name }) => `${studentUrl}#${TASK_FRAGMENT}${encodeURIComponent(name)}`,
    assess: false,
    best: true,
    total: _('Grade'),
    totalTitle: _('Grade of each student in the other components: the average of the best tasks that count of each component, weighed by its weight'),
    averageTitle: _('Average of the students graded in each task'),
    itemsInRows: _('Show the tasks in the rows'),
  },
  courses: {
    field: 'course',
    unitType: 'term',
    read: ({
      number, title, name, weight,
    }) => ({
      key: name, weight, short: String(number), long: `${number} ${title}`.trim(),
    }),
    gradeUrl: () => null,
    assess: false,
    total: _('Average'),
    totalTitle: _('Average of each student in the courses that they finished, weighed by the credits of each one'),
    averageTitle: _('Average of the students who finished each course'),
    itemsInRows: _('Show the courses in the rows'),
  },
};
// Smallest widths of the column of the headers of the rows and of the other columns, the largest
// width of both, and the largest ones that they take by default, in em
const MIN_HEADER_WIDTH = 3;
const MIN_CELL_WIDTH = 2;
const MAX_WIDTH = 40;
const DEFAULT_HEADER_WIDTH = 20;
const DEFAULT_CELL_WIDTH = 6;
// The smallest and the default width of the column of the materials that cover each concept, and
// the one from which it shows their titles after their numbers, in em
const MIN_MATERIALS_WIDTH = 4;
const DEFAULT_MATERIALS_WIDTH = 18;
const TITLES_WIDTH = 12;
// What the icon of the dates of a student in an exercise tells, by its state
// (StudentDates.extension() of student_dates.py), which colors it (progress-table.css)
const EXTENSION_TEXTS = {
  early: _('Moved up to %(date)s'),
  current: _('Extended until %(date)s'),
  expired: _('Extension expired on %(date)s'),
};
// Width of the icon before the label of a concept without materials, in em (progress-table.css)
const ICON_WIDTH = 1.5;
// Width of the avatar of a student before their name in the header of a row, in em
// (progress-table.css)
const AVATAR_WIDTH = 2.25;
// Room beyond its short label, in em, from which a header shows its long label, cropped if it
// does not fit: the title of a content after its number, or the full name of a student. The
// narrowest columns, as wide as a total or an average with its decimals, show only the short ones
const LONG_LABEL_ROOM = 3;
// Decimals of the summaries of the last row and column: the totals of the students, the averages
// of the contents, and the average of the totals
const SUMMARY_DECIMALS = 2;

// The average of the values that are not null, as =AVERAGE() of spreadsheets, or null if all are
function average(values) {
  const known = values.filter((value) => value !== null);
  return known.length ? known.reduce((sum, value) => sum + value, 0) / known.length : null;
}

// A width of a column stored in localStorage, which may have any value: a number of pixels in a
// sensible range, or else undefined
function storedWidth(value) {
  return Number.isFinite(value) && value > 0 && value < 10000 ? value : undefined;
}

// The warning for the professor about a concept that the given problems and pages cite, or an empty
// text if the students see some of them
function coverageWarning(materials) {
  if (materials.length === 0) {
    return _('No content of the course covers this concept: add it to the concepts of a problem or page');
  }
  return materials.every(({ draft }) => draft)
    ? _('Only drafts cover this concept, and students do not see them') : '';
}

// The items of a kind of KINDS (the contents, as section_progress.py of the server sends them: the
// units and graded exercises of the version of the course of a section, the topics and concepts
// of its concept map, or the components of its assessment scheme and their tasks), with their
// depth below the items of the first level, the units that contain each one, the nearest one
// (parent, null at the first level), the items right inside each unit (children), the items
// inside each unit that are not units (its exercises), in a component, how many of its best
// tasks count (0 for all of them), and, in a concept, the problems and pages of the course that
// cite it, from the ones of the table by their names, and the warning for the professor when the
// students see none of them
function readContents(contents, kind, materials) {
  // Units that contain the current content, from the outermost one
  const open = [];
  const top = Number(contents[0]?.level);
  return contents.map((content, index) => {
    const level = Number(content.level);
    while (open.length && open.at(-1).level >= level) {
      open.pop();
    }
    const unit = content.type === kind.unitType;
    const {
      key, weight, short, long, counted,
    } = kind.read(content);
    const covering = (content.materials ?? []).filter((name) => Object.hasOwn(materials, name))
      .map((name) => materials[name]);
    const item = {
      index,
      type: content.type,
      unit,
      level,
      depth: Math.max(level - top, 0) || 0,
      name: key,
      weight: Number(weight ?? 0),
      short,
      long,
      title: long,
      search: fold(`${short} ${long}`),
      units: [...open],
      parent: open.at(-1) ?? null,
      children: [],
      exercises: [],
      counted: Number.isSafeInteger(counted) && counted > 0 ? counted : 0,
      materials: covering,
      warning: kind.materials && !unit ? coverageWarning(covering) : '',
    };
    item.parent?.children.push(item);
    if (unit) {
      open.push(item);
    } else {
      open.forEach((parent) => parent.exercises.push(item));
    }
    return item;
  });
}

// The students of a section, with their username as short label and their full name as long one,
// their id, which the links to their reviews take (null if it is not valid), the URL of their
// avatar (null without one), their later deadlines and earlier openings by the names of the
// exercises, which only the table of the exercises has, and, only in the table of a study plan,
// their email, whether they have an account, and the positions of the sections of their grades
function readStudents(students) {
  return students.map(({
    id, username, fullname, grades, avatar, extensions, email = '', account = true, attempts = {},
  }, index) => ({
    index,
    id: Number.isSafeInteger(id) && id > 0 ? id : null,
    type: 'student',
    unit: false,
    depth: 0,
    short: String(username),
    long: String(fullname || username),
    title: fullname ? `${fullname} (${username})` : String(username),
    search: fold(`${username} ${fullname} ${email}`),
    email: String(email),
    hasAccount: account,
    attempts,
    avatar: typeof avatar === 'string' ? avatar : null,
    extensions: extensions && typeof extensions === 'object' ? extensions : {},
    grades: grades && typeof grades === 'object' ? grades : {},
  }));
}

// A cell with a grade in the color of its level, empty for no grade (null), with the classes of
// its role, if any: unit, total, or average (false for none), and the options of showGrade() of
// progress.js: its decimals, and whether the student attempted something (gray if not)
function gradeCell(grade, classes = [], options = {}) {
  const cell = document.createElement('td');
  cell.classList.add(...classes.filter(Boolean));
  showGrade(cell, grade, options);
  return cell;
}

// A cell with the average of a content, with its decimals
function averageCell(grade) {
  return gradeCell(grade, ['average'], { decimals: SUMMARY_DECIMALS });
}

// The separator at the end of a header that sets the width of the headers of the rows (axis
// header) or of the other columns (cell). Only the first one of the columns is in the order of
// the Tab key, so the keyboard does not stop at each column
function headerResizer(axis, focusable) {
  const label = axis === 'header' ? _('Width of the headers of the rows') : _('Width of the columns');
  return columnResizer(axis, label, { focusable });
}

// The progress of the students of a section in a tab of its page (section.html): a table of the
// items of a kind of KINDS (its contents: the units and graded exercises of the version of the
// course of the section, in the Exercises tab, the topics and concepts of its concept map, in
// the Concepts tab, or the components of tasks of its assessment scheme and their tasks, in the
// Others tab) and of its students, whose cells are their grades (the achievement of a concept, the
// score of a task), empty for the items that a student has not attempted (or a concept without
// levels, a task without score), and for the units where they attempted none. The grade of a unit
// weighs the grades of its items by their weights (the exercises, their points by default), as the
// course page does, and the one of a component averages the best tasks that count of the student, a
// task without score counting 0, with the others crossed out (data-dropped), as task_grade.py does.
// The total of each student weighs them too: the progress in the exercises, the grade of their
// concepts, or the grades of the components weighed by their weights, in the last row or column, a
// gray 0 for the ones who attempted nothing. The average of each item, in the other one, is the one
// of the students who attempted it, as the average of the totals in the corner where both meet,
// without the students who attempted nothing. The totals and averages have two decimals. The last
// row has the color of the headers (progress-table.css). Every grade takes the color of its level
// (progress.js), and the names of the students link to their pages in the section
// (section_student.py), as the grades of the exercises to their reviews, and the achievements of
// the concepts to their rows in those pages, where the empty cells of the concepts open a new
// assessment (assess()). The exercises whose deadline was extended for a student, or that open
// earlier for them, have an icon before their grade, also without one (markExtension()).
// The concepts have a column more after their headers (or a row, when the students are in the rows)
// with the problems and pages of the course that cover each one, as links to them, which the menu
// above the table hides (table-columns.js). The headers of the concepts that none covers for the
// students are red, after a warning.
// The kind with more items goes in the rows, unless the professor chose the other one with the
// button of the corner, and the headers show short labels (the number of an exercise, the code of
// a concept, the username of a student) or long ones (with the title, the name, the full name) as
// their width lets, which the professor drags at their edges, cropped without marks. The
// orientation and the widths of each one are kept in localStorage, by section and table. The
// search above the table filters the students and the items whose texts contain its words
export default class ProgressTable {
  // The table, HTMLTableElement, and its frame, which the filter hides when nothing matches, and
  // which scrolls the table sideways while it is wider than the page, HTMLElement
  table;

  frame;

  // The container of the search and the frame, as wide as the table (keepWidth()), HTMLElement
  container;

  // The search above the table, HTMLFormElement, and the text that says that nothing matches it,
  // HTMLElement
  form;

  empty;

  // The kind of the contents of the table, one of KINDS, Object, and the id of the section, which
  // the links to its students take (NaN if it is not valid), number
  kind;

  section;

  // Units and exercises (or topics and concepts), and students, as items of the rows or columns,
  // Object[]
  contents;

  students;

  // Whether some student has an avatar, so every header of a student has its place, boolean
  hasAvatars;

  // Grade of each student in each content, null if they have none, as grades[content][student],
  // whether it does not count, since the best tasks of its component count, dropped[content]
  // [student], their total progress in the course, totals[student], whether they attempted some
  // exercise, attempted[student], and the average of each content, averages[content], null if no
  // student attempted it, number[][], boolean[][], number[], boolean[], and number[]
  grades;

  dropped;

  totals;

  attempted;

  averages;

  // Kind of the items of the rows, 'contents' or 'students', string
  rows;

  // Widths of the headers of the rows, of the other columns, and of the column of the materials
  // that the professor chose for each kind of the rows, as { contents: { header, cell, materials },
  // students: ... }, in pixels, Object
  widths = {};

  // Default widths of the headers, of the cells, and of the materials for each kind of the rows,
  // Object
  defaultWidths = {};

  // The label of each header of the table, with its text (Text), its item, its axis ('row' or
  // 'column'), and its short and long widths, Object[]
  labels = [];

  // The links of the materials that cover the concepts, with their material, Object[]
  materialLinks = [];

  // The rows of the items of the rows, HTMLTableRowElement[], and the cells of the column of each
  // item of the columns, HTMLTableCellElement[][]
  rowElements = [];

  columnCells = [];

  // Pixels of an em of the table, number
  em = 16;

  // Pixels of the widest grade of the cells of the columns, number
  gradeWidth = 0;

  // Name of the kind, which is also the tab of the page of a student with its items, string
  tab;

  // Key of localStorage with the orientation and the widths of the table of this section, string
  key;

  // The sections of the grades of the students of a study plan, whose table extends this one
  // (admin/plan-progress.js), none in the page of a section, [{ title: string, current: boolean }]
  sections = [];

  // The columns that the menu above the table hides, TableColumns, or null without a menu
  columns = null;

  // What follows the width of the table, ResizeObserver, and of the window, AbortController
  observer = null;

  listeners = new AbortController();

  constructor(table) {
    this.table = table;
    this.frame = table.parentElement;
    this.container = this.frame.parentElement;
    this.form = document.querySelector(`form[aria-controls="${table.id}"]`);
    const kind = Object.hasOwn(KINDS, table.dataset.kind) ? table.dataset.kind : 'exercises';
    this.kind = KINDS[kind];
    this.tab = kind;
    this.empty = document.getElementById(`${kind}_empty`);
    this.section = Number(table.dataset.section);
    const {
      contents, students, materials, sections,
    } = JSON.parse(table.dataset.progress);
    this.sections = sections ?? [];
    this.contents = readContents(contents, this.kind, materials ?? {});
    this.students = readStudents(students);
    this.hasAvatars = this.students.some((student) => student.avatar);
    this.key = this.storageKey();
    this.computeGrades();
  }

  // The key of localStorage of the table, which the tables of other pages change
  storageKey() {
    return `section:${this.table.dataset.section}:${this.tab}`;
  }

  // Shows the table, in the orientation that the professor chose, or with the kind with more
  // items in the rows, and filters it while the professor types. Labels are measured once the
  // fonts of the page are ready. The browser may restore the text of the search when the user
  // goes back to the page, so the table starts filtered by it
  async start() {
    this.load();
    const menu = this.form.querySelector('.column_menu');
    if (menu) {
      // The columns that it hides, for the rules of progress-table.css
      this.columns = new TableColumns(this.table, menu, `${this.key}/columns`);
      menu.addEventListener('change', () => this.refit());
    }
    await document.fonts.ready;
    this.render();
    this.table.addEventListener('click', ({ target }) => {
      if (target.closest('.transpose')) {
        this.transpose();
      } else if (target.closest('.assess')) {
        this.assess(target.closest('.assess'));
      }
    });
    setupResizers(this.table, {
      width: (axis) => this.width(axis),
      resize: (axis, width) => this.resize(axis, width),
      save: () => {
        this.save();
        this.refit();
      },
    });
    setupPageFilter(this.form, () => this.filter());
    // The table changes its width when it is resized, transposed, filtered, or shown, and the page
    // when the window does. Only the table is observed: the frame changes its height when its
    // scroll bar shows, which would observe it again in the same frame of the page
    const fit = () => fitFrame(this.frame, this.table);
    this.observer = new ResizeObserver(fit);
    this.observer.observe(this.table);
    window.addEventListener('resize', fit, { signal: this.listeners.signal });
  }

  // Forgets the table, which the page is about to replace with another one
  stop() {
    this.observer?.disconnect();
    this.listeners.abort();
  }

  // Computes the grades of every student in every content, the ones that do not count, their
  // totals, whether they attempted something, and the averages. The totals weigh the exercises,
  // or the units of the first level of a kind whose units count the best of their items (the
  // components of the scheme)
  computeGrades() {
    const summed = this.contents.filter((content) => (this.kind.best
      ? content.unit && !content.parent : !content.unit));
    this.dropped = this.contents.map(() => this.students.map(() => false));
    this.grades = this.contents.map(() => this.students.map(() => undefined));
    this.contents.forEach((content) => this.students.forEach((student) => {
      this.gradeOf(content, student);
    }));
    const materials = (student) => summed.filter((item) => this.counts(item, student))
      .map((item) => ({ grade: this.grades[item.index][student.index], weight: item.weight }));
    this.totals = this.students.map((student) => weightedProgress(materials(student)));
    this.attempted = this.students.map((student) => someAttempted(materials(student)));
    this.averages = this.grades.map((row, index) => average(row
      .filter((_grade, student) => this.counts(this.contents[index], this.students[student]))));
  }

  // Whether the grade of the student in the content counts in the total, in the ones of the units
  // that have it, and in its average, also as a 0 if the student has none, which the tables of
  // other pages change
  counts() { // eslint-disable-line class-methods-use-this
    return true;
  }

  // Returns the grade of the student in the content, computed once: their grade in an exercise,
  // the progress weighed by the weights of the exercises of a unit, or, in a component of a scheme
  // (a unit with units inside, of a kind that counts the best items), its components weighed by
  // their weights. A unit where the student attempted nothing has no grade, and the others count
  // as 0
  gradeOf(content, student) {
    const known = this.grades[content.index][student.index];
    if (known !== undefined) {
      return known;
    }
    const grade = (exercise) => (Object.hasOwn(student.grades, exercise.name)
      ? Number(student.grades[exercise.name]) : null);
    let value = null;
    if (!content.unit) {
      value = grade(content);
    } else if (this.kind.best && content.children.some((child) => child.unit)) {
      const parts = content.children.filter((child) => child.unit)
        .map((child) => ({ grade: this.gradeOf(child, student), weight: child.weight }));
      value = someAttempted(parts) ? weightedProgress(parts) : null;
    } else {
      const materials = content.exercises.filter((exercise) => this.counts(exercise, student))
        .map((exercise) => ({ grade: grade(exercise), weight: exercise.weight }));
      if (someAttempted(materials)) {
        value = weightedProgress(this.kind.best ? this.keepBest(content, student, materials)
          : materials);
      }
    }
    this.grades[content.index][student.index] = value;
    return value;
  }

  // Returns the materials of the best tasks of the student in the component that count, and marks
  // the other ones dropped. Between equal grades, the earlier tasks count, as best_tasks() of
  // task_grade.py does (sort() is stable)
  keepBest(component, student, materials) {
    const ranked = materials.map((material, position) => ({ ...material, position }))
      .sort((one, other) => (other.grade ?? 0) - (one.grade ?? 0));
    const kept = ranked.slice(0, component.counted || ranked.length);
    ranked.slice(kept.length).forEach(({ position }) => {
      this.dropped[component.exercises[position].index][student.index] = true;
    });
    return kept;
  }

  // A cell with the total of the student of the index, with the decimals of the summaries, gray if
  // they attempted nothing
  totalCell(index) {
    const options = { decimals: SUMMARY_DECIMALS, attempted: this.attempted[index] };
    return gradeCell(this.totals[index], ['total'], options);
  }

  // The URL of the page of the student in the section (section_student.py), or null if the ids
  // are not valid
  studentUrl(student) {
    return student.id !== null && Number.isSafeInteger(this.section) && this.section > 0
      ? `/section/${this.section}/student/${student.id}` : null;
  }

  // The content and the student of a cell, from the items of its row and of its column
  pair(row, column) {
    return this.rows === 'contents' ? [row, column] : [column, row];
  }

  // Adds to the cell of the row and column what it has besides its grade, which the tables of other
  // pages change
  completeCell(cell, row, column) {
    this.linkCell(cell, row, column);
    this.markExtension(cell, row, column);
  }

  // Makes the grade of a student in an item, in the cell of the row and column, a link: to the
  // review of an exercise for the student, where the professor sees their solution or answers, or
  // to the row of a concept in the page of the student. The empty cell of a concept gets the
  // button that assesses it (assessButton()). Units, and exercises that the student has not
  // attempted (empty cells), have no link
  linkCell(cell, row, column) {
    const [content, student] = this.pair(row, column);
    const studentUrl = this.studentUrl(student);
    const url = studentUrl && !content.unit ? this.kind.gradeUrl(studentUrl, content) : null;
    if (!url) {
      return;
    }
    if (cell.textContent) {
      const link = document.createElement('a');
      link.href = url;
      link.textContent = cell.textContent;
      cell.replaceChildren(link);
    } else if (this.kind.assess) {
      cell.append(ProgressTable.assessButton(studentUrl, content, student));
    }
  }

  // Adds an icon to the cell of the row and column if the deadline of its exercise was extended
  // for its student, or if it opens earlier for them, also by the dates of its unit: before the
  // grade, inside its link, or alone if the student has not attempted the exercise, in the color of
  // its state (progress-table.css), with the date in its title. The units have no icon
  markExtension(cell, row, column) {
    const [content, student] = this.pair(row, column);
    if (content.unit || !Object.hasOwn(student.extensions, content.name)) {
      return;
    }
    const { date, state } = student.extensions[content.name];
    if (!Object.hasOwn(EXTENSION_TEXTS, state)) {
      return;
    }
    cell.title = EXTENSION_TEXTS[state].replace('%(date)s', dateText(new Date(date)));
    const icon = ProgressTable.icon('extended', 'more_time', cell.title);
    icon.dataset.state = state;
    (cell.querySelector('a') ?? cell).prepend(icon);
  }

  // The button of the empty cell of a student in a concept, which shows under the pointer or the
  // keyboard focus (progress-table.css), with the name of the concept and of the student in its
  // title
  static assessButton(studentUrl, content, student) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'assess small quiet confirm material-symbols-outlined';
    button.dataset.student = studentUrl;
    button.dataset.concept = content.name;
    button.title = _('New assessment of %(concept)s for %(student)s', {
      concept: content.long, student: student.long,
    });
    button.ariaLabel = button.title;
    button.textContent = 'add_circle';
    return button;
  }

  // Opens a new assessment of the concept of the button for its student, unless their last one is
  // still open (POST .../concept/<code>/new of section_student.py), and goes to the row of the
  // concept in the page of the student, which focuses its first level, so the professor types the
  // levels at once. A request that fails still goes there: the page shows the state of the concept,
  // e.g. with its [+]
  async assess(button) {
    const { student, concept } = button.dataset;
    button.disabled = true;
    try {
      await fetch(`${student}/concept/${encodeURIComponent(concept)}/new`, {
        method: 'POST',
        headers: { 'X-CSRFToken': this.table.dataset.csrfToken },
        signal: AbortSignal.timeout(ASSESS_TIMEOUT),
      });
    } catch {
      // The page of the student tells the state of the concept anyway
    }
    // A page that the browser restores when the professor goes back has the button enabled
    button.disabled = false;
    window.location.assign(conceptUrl(student, concept));
  }

  // Reads the orientation and the widths kept for this section, checked: localStorage is not
  // trusted. Without them, the kind with more items goes in the rows
  load() {
    let saved = null;
    try {
      saved = JSON.parse(window.localStorage.getItem(this.key));
    } catch {
      saved = null;
    }
    const more = this.contents.length >= this.students.length ? 'contents' : 'students';
    this.rows = ['contents', 'students'].includes(saved?.rows) ? saved.rows : more;
    ['contents', 'students'].forEach((rows) => {
      const widths = saved?.widths?.[rows];
      this.widths[rows] = {
        header: storedWidth(widths?.header),
        cell: storedWidth(widths?.cell),
        materials: storedWidth(widths?.materials),
      };
    });
  }

  // Keeps the orientation and the widths that the professor chose
  save() {
    window.localStorage.setItem(this.key, JSON.stringify({ rows: this.rows, widths: this.widths }));
  }

  // The items of the rows and of the columns, Object[]
  get rowItems() {
    return this.rows === 'contents' ? this.contents : this.students;
  }

  get columnItems() {
    return this.rows === 'contents' ? this.students : this.contents;
  }

  // The grade of the item of a row in the item of a column, null if it has none
  grade(row, column) {
    return this.rows === 'contents' ? this.grades[row.index][column.index]
      : this.grades[column.index][row.index];
  }

  // Whether the grade of the item of a row in the item of a column does not count
  isDropped(row, column) {
    return this.rows === 'contents' ? this.dropped[row.index][column.index]
      : this.dropped[column.index][row.index];
  }

  // Shows the rows and columns of the orientation: the corner with the button that transposes
  // the table, the headers of the columns, the summary column at the end, the rows, and the
  // summary row at the bottom. The totals of the students are in the last row or column, and
  // the averages of the contents in the other one
  render() {
    this.table.querySelectorAll(':scope > :is(thead, tbody, tfoot)').forEach((part) => part.remove());
    this.labels = [];
    this.materialLinks = [];
    this.columnCells = this.columnItems.map(() => []);
    const contentsInRows = this.rows === 'contents';
    const head = document.createElement('thead');
    const headRow = head.insertRow();
    headRow.append(this.corner());
    const materialsColumn = this.kind.materials && contentsInRows;
    if (materialsColumn) {
      const header = this.materialsHeader('column');
      header.append(columnResizer('materials', _('Width of the course contents')));
      headRow.append(header);
    }
    this.columnItems.forEach((item, index) => {
      const header = this.header(item, 'column');
      header.append(headerResizer('cell', index === 0));
      headRow.append(header);
      this.columnCells[index].push(header);
    });
    headRow.append(this.summaryHeader(contentsInRows ? 'average' : 'total'));
    const body = document.createElement('tbody');
    if (this.kind.materials && !contentsInRows) {
      body.append(this.materialsRow());
    }
    this.rowElements = this.rowItems.map((row) => {
      const element = body.insertRow();
      element.dataset.type = row.type;
      element.append(this.header(row, 'row'));
      if (materialsColumn) {
        element.append(this.materialsCell(row));
      }
      this.columnItems.forEach((column, index) => {
        const cell = gradeCell(this.grade(row, column), [(row.unit || column.unit) && 'unit']);
        if (this.isDropped(row, column)) {
          cell.dataset.dropped = '';
          cell.title = _('It does not count: the best tasks of the component count');
        }
        this.completeCell(cell, row, column);
        element.append(cell);
        this.columnCells[index].push(cell);
      });
      element.append(contentsInRows ? averageCell(this.averages[row.index])
        : this.totalCell(row.index));
      return element;
    });
    const foot = document.createElement('tfoot');
    const footRow = foot.insertRow();
    footRow.append(this.summaryHeader(contentsInRows ? 'total' : 'average', 'row'));
    if (materialsColumn) {
      footRow.append(this.materialsCell());
    }
    this.columnItems.forEach((column, index) => {
      const cell = contentsInRows ? this.totalCell(column.index)
        : averageCell(this.averages[column.index]);
      footRow.append(cell);
      this.columnCells[index].push(cell);
    });
    // The average of the totals of the students who attempted something, where the totals and the
    // averages meet, as the averages of the contents leave out the students who did not attempt
    // them
    const totals = this.totals.map((total, index) => (this.attempted[index] ? total : null));
    const options = { decimals: SUMMARY_DECIMALS };
    footRow.append(gradeCell(average(totals), ['total', 'average'], options));
    this.table.dataset.rows = this.rows;
    this.table.append(head, body, foot);
    this.measure();
    this.applyWidths();
    this.refit();
  }

  // The header of the column or of the row (axis) of the materials that cover each concept. The
  // one of the row counts in the width of the headers of the rows, as the ones of the students
  materialsHeader(axis) {
    const header = document.createElement('th');
    header.scope = axis === 'row' ? 'row' : 'col';
    header.className = 'materials';
    header.title = _('Problems and pages of the course that cover each concept');
    const label = document.createElement('span');
    label.className = 'label';
    label.textContent = _('Course contents');
    header.append(label);
    if (axis === 'row') {
      const item = { short: label.textContent, long: label.textContent };
      this.labels.push({
        span: label, text: label.firstChild, item, axis,
      });
    }
    return header;
  }

  // The cell with the problems and pages that cover the concept of the item, if any, as links to
  // them, which fitLabels() names with their numbers or also with their titles. The ones that
  // are drafts have a mark
  materialsCell(item = null) {
    const cell = document.createElement('td');
    cell.className = 'materials';
    if (item?.materials.length) {
      const list = document.createElement('ul');
      item.materials.forEach((material) => {
        // Who coordinates the course without seeing its contents gets no links
        const link = document.createElement(material.url ? 'a' : 'span');
        if (material.url) {
          link.href = material.url;
        }
        link.title = `${material.number} ${material.title}`;
        if (material.draft) {
          link.dataset.draft = '';
          link.title += ` (${_('Draft')})`;
        }
        this.materialLinks.push({ link, material });
        const element = document.createElement('li');
        element.append(link);
        list.append(element);
      });
      cell.append(list);
    }
    return cell;
  }

  // The row of the materials that cover the concepts of the columns
  materialsRow() {
    const row = document.createElement('tr');
    row.className = 'materials';
    row.append(this.materialsHeader('row'));
    this.columnItems.forEach((item, index) => {
      const cell = this.materialsCell(item);
      row.append(cell);
      this.columnCells[index].push(cell);
    });
    row.append(document.createElement('td'));
    return row;
  }

  // The header of the totals of the students (Progress of the exercises, Grade of the concepts) or
  // of the averages of the items (Average), in the last column or in the last row
  summaryHeader(summary, axis = 'column') {
    const header = document.createElement('th');
    header.scope = axis === 'row' ? 'row' : 'col';
    header.className = summary;
    if (summary === 'total') {
      header.textContent = this.kind.total;
      header.title = this.kind.totalTitle;
    } else {
      header.textContent = _('Average');
      header.title = this.kind.averageTitle;
    }
    return header;
  }

  // The corner of the table, with the button that transposes it and the separator that sets the
  // width of the headers of the rows
  corner() {
    const corner = document.createElement('td');
    corner.className = 'corner';
    const title = this.rows === 'contents' ? _('Show the students in the rows')
      : this.kind.itemsInRows;
    corner.append(transposeButton(title), headerResizer('header', true));
    return corner;
  }

  // The header of the item in a row or in a column, with its label, which fitLabels() makes short
  // or long, and its whole text in its title. The label of a student is a link to the same tab of
  // their page, which starts with their avatar, if some student has one, and the one of a concept
  // that the students find in no material starts with a warning, also in the title of the header
  header(item, axis) {
    const header = document.createElement('th');
    header.scope = axis === 'row' ? 'row' : 'col';
    if (item.unit) {
      header.className = 'unit';
    }
    header.title = item.title;
    if (axis === 'row') {
      // Rows of contents are indented by their depth in the course or in the concept map, as the
      // course page does
      header.style.setProperty('--depth', item.depth);
    }
    const label = item.type === 'student' ? this.studentLabel(item) : document.createElement('span');
    label.classList.add('label');
    if (item.type === 'student' && this.hasAvatars) {
      label.append(ProgressTable.avatarOf(item));
    }
    if (item.warning) {
      header.dataset.warning = '';
      header.title += `\n${item.warning}`;
      label.append(ProgressTable.icon('coverage_warning', 'warning', item.warning));
    }
    const text = document.createTextNode(item.long);
    label.append(text);
    header.append(label);
    this.labels.push({
      span: label, text, item, axis,
    });
    return header;
  }

  // The element with the name of the student in their header, a link to their page, if they have
  // one, which the tables of other pages change
  studentLabel(student) {
    const url = this.studentUrl(student);
    const label = document.createElement(url ? 'a' : 'span');
    if (url) {
      label.href = `${url}#${this.tab}`;
    }
    return label;
  }

  // The avatar of the student, or the icon of a person if they have none, so the names line up. The
  // name follows it, so it has no text of its own
  static avatarOf(student) {
    const avatar = document.createElement(student.avatar ? 'img' : 'span');
    avatar.className = 'avatar';
    if (student.avatar) {
      avatar.alt = '';
      // The table of a large section loads only the avatars that the window shows
      avatar.loading = 'lazy';
      avatar.src = student.avatar;
    } else {
      avatar.classList.add('material-symbols-outlined');
      avatar.ariaHidden = 'true';
      avatar.textContent = 'person';
    }
    return avatar;
  }

  // An icon of the given class and glyph, with what it tells for assistive technologies
  static icon(className, glyph, text) {
    const icon = document.createElement('span');
    icon.className = `${className} material-symbols-outlined`;
    icon.role = 'img';
    icon.ariaLabel = text;
    icon.textContent = glyph;
    return icon;
  }

  // Measures the short and long label of each header in its font, with the indentation of the
  // rows, also of the hidden ones, and the widest grade of the columns, and finds the default
  // widths: the widest long label of the headers of the rows, and the widest short label of the
  // columns, within their bounds
  measure() {
    const context = document.createElement('canvas').getContext('2d');
    const tableStyle = window.getComputedStyle(this.table);
    this.em = parseFloat(tableStyle.fontSize) || 16;
    // The widest grade is 100 in bold, as complete, with the decimals of the totals or averages
    // of the last row. Its digits are measured as zeros: the table shows them as wide as each
    // other (tabular-nums), and the canvas may measure narrower ones
    context.font = `bold ${tableStyle.fontSize} ${tableStyle.fontFamily}`;
    const widest = gradeText(100, SUMMARY_DECIMALS);
    this.gradeWidth = context.measureText(widest.replace(/\d/g, '0')).width;
    let header = 0;
    let cell = 0;
    this.labels.forEach((label) => {
      const style = window.getComputedStyle(label.span);
      context.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
      const padding = (parseFloat(style.paddingInlineStart) || 0)
        + (label.item.warning ? ICON_WIDTH * this.em : 0)
        + (label.axis === 'row' && this.hasAvatars && label.item.type === 'student'
          ? AVATAR_WIDTH * this.em : 0);
      Object.assign(label, {
        short: padding + context.measureText(label.item.short).width,
        long: padding + context.measureText(label.item.long).width,
      });
      if (label.axis === 'row') {
        header = Math.max(header, label.long);
      } else {
        cell = Math.max(cell, label.short);
      }
    });
    this.defaultWidths[this.rows] = {
      header: this.bounded('header', Math.min(header, DEFAULT_HEADER_WIDTH * this.em)),
      cell: this.bounded('cell', Math.min(cell, DEFAULT_CELL_WIDTH * this.em)),
      materials: this.bounded('materials', DEFAULT_MATERIALS_WIDTH * this.em),
    };
  }

  // The width of the headers of the rows, of the cells, or of the materials (axis), in pixels,
  // within its bounds: the cells are never narrower than their widest grade, so the labels of
  // their headers take the width that their columns have
  bounded(axis, width) {
    const min = {
      header: MIN_HEADER_WIDTH * this.em,
      cell: Math.max(MIN_CELL_WIDTH * this.em, Math.ceil(this.gradeWidth)),
      materials: MIN_MATERIALS_WIDTH * this.em,
    }[axis];
    return Math.round(Math.min(Math.max(width, min), MAX_WIDTH * this.em));
  }

  // The width of the headers of the rows, of the cells, or of the materials (axis) of the current
  // orientation: the one that the professor chose, or else the default one, in pixels
  width(axis) {
    return this.bounded(axis, this.widths[this.rows][axis] ?? this.defaultWidths[this.rows][axis]);
  }

  // Sets the widths of the columns, tells them to assistive technologies, and fits the labels
  applyWidths() {
    ['header', 'cell', 'materials'].forEach((axis) => {
      const width = this.width(axis);
      this.table.style.setProperty(`--${axis}-width`, `${width}px`);
      const min = this.bounded(axis, 0);
      tellWidth(this.table, axis, { min, max: this.bounded(axis, Infinity), width });
    });
    this.fitLabels();
  }

  // Shows the long label of each header if it fits, or if the header has room for more than its
  // short one, or else the short one. Both are cropped where the header ends. The materials show
  // their titles after their numbers if their column, or the one of their concept, has room
  fitLabels() {
    const widths = { row: this.width('header'), column: this.width('cell') };
    const room = LONG_LABEL_ROOM * this.em;
    this.labels.forEach((label) => {
      const width = widths[label.axis];
      // A pixel more, for the rounding of the measures
      const long = width + 1 >= label.long || width >= label.short + room;
      const text = long ? label.item.long : label.item.short;
      if (label.text.data !== text) {
        label.text.data = text;
      }
    });
    const titles = this.width(this.rows === 'contents' ? 'materials' : 'cell')
      >= TITLES_WIDTH * this.em;
    this.materialLinks.forEach(({ link, material: { number, title } }) => {
      link.textContent = titles ? `${number} ${title}` : number;
    });
  }

  // Sets the width of the headers of the rows, of the cells, or of the materials (axis)
  resize(axis, width) {
    this.widths[this.rows][axis] = this.bounded(axis, width);
    this.applyWidths();
  }

  // Puts the students in the rows and the contents in the columns, or the other way around, and
  // keeps the focus on the button
  transpose() {
    this.rows = this.rows === 'contents' ? 'students' : 'contents';
    this.save();
    this.render();
    this.table.querySelector('.transpose').focus();
  }

  // Filters the table again after its columns changed their widths, their number, or their items,
  // which changes the width that it keeps during a search
  refit() {
    keepWidth(this.container, false);
    this.filter();
  }

  // Shows the rows and columns of the items for which isShown() is true, and hides the others
  showItems(isShown) {
    this.rowItems.forEach((item, index) => { this.rowElements[index].hidden = !isShown(item); });
    this.columnItems.forEach((item, index) => {
      this.columnCells[index].forEach((cell) => { cell.hidden = !isShown(item); });
    });
  }

  // Shows only the students and contents that contain the words of the search, ignoring case and
  // accents: student:ana looks only in the usernames and full names of the students, exercise:2.3
  // only in the numbers and titles of the exercises (concept:loop in the codes and names of the
  // concepts and topics), and a word without a field in both, and
  // filters each kind where it is found (several students may match, e.g. two named Ana, and more
  // words narrow them). A unit that matches shows its contents, and a content shows the units that
  // contain it. The totals and averages stay the ones of the whole section, which may have no
  // students yet, as a study plan no courses
  filter() {
    const terms = searchTerms(this.form, ['student', this.kind.field]);
    this.form.querySelector('.clear').hidden = terms.length === 0;
    keepWidth(this.container, terms.length > 0, () => {
      this.frame.hidden = false;
      this.showItems(() => true);
    });
    const studentWords = [];
    const contentWords = [];
    let found = true;
    terms.forEach(({ field, text: word }) => {
      if (!word) {
        return;
      }
      const inStudents = field === 'student'
        || (!field && this.students.some((student) => student.search.includes(word)));
      const inContents = field === this.kind.field
        || (!field && this.contents.some((content) => content.search.includes(word)));
      if (inStudents) {
        studentWords.push(word);
      }
      if (inContents) {
        contentWords.push(word);
      }
      found &&= inStudents || inContents;
    });
    const matches = (item, itemWords) => itemWords.every((word) => item.search.includes(word));
    this.students.forEach((student) => { student.shown = matches(student, studentWords); });
    this.contents.forEach((content) => { content.matched = matches(content, contentWords); });
    this.contents.forEach((content) => {
      content.shown = content.matched || content.units.some((unit) => unit.matched);
    });
    this.contents.filter((content) => content.shown)
      .forEach((content) => content.units.forEach((unit) => { unit.shown = true; }));
    this.showItems((item) => item.shown);
    found &&= (this.students.length === 0 || this.students.some((student) => student.shown))
      && (this.contents.length === 0 || this.contents.some((content) => content.shown));
    this.frame.hidden = !found;
    this.empty.hidden = found;
  }
}
