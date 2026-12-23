import '../components/tab-control.js';
import ConceptTable, { localTime } from '../concept-table.js';
import { fold, searchTerms, setupPageFilter } from '../filter.js';
import _ from '../i18n.js';
import {
  gradeLevel, gradeText, someAttempted, weightedProgress,
} from '../progress.js';
import TableColumns from '../table-columns.js';
import DeadlineEditor from './deadline-editor.js';

// Fields of the search of the contents that look only in the concepts, e.g. concept:loop, in
// English, as the links of the concepts write them (concept_query() of
// courses/material_concepts.py), and in the language of the page
const CONCEPT_FIELDS = ['concept', fold(_('concept'))];
// Milliseconds after the last change of the search until the URL keeps it: browsers limit how
// often a page changes its URL
const URL_DELAY = 300;
// Bounds of the widths of the columns that the user resizes, in em: the one of the concepts, whose
// largest one is a share of the page, as courses.css clamps it, and the bar of the progress
const MIN_CONCEPTS_WIDTH = 5;
const MAX_CONCEPTS_SHARE = 0.45;
const MAX_BAR_WIDTH = 30;
// Sizes of the deadlines, from the largest one: whole (Sat Apr-03 23:59), without their time, and
// without their weekday too (data-date-size of the table, rules of courses.css), each with the
// least width that it leaves to the column of the contents, in em
const DATE_SIZES = [['long', 18], ['medium', 12], ['short', 0]];
// What the deadlines show (data-dates of the table, rules of courses.css), in the order of the
// button of their header: the dates of the section, the weeks of the plan of the course, which only
// its professor and administrators have, and the time left. Each one with its name, and the
// elements of the page that it shows
const DATE_VIEWS = {
  section: { name: _('Dates'), elements: 'td.deadline time' },
  plan: { name: _('Plan of the course'), elements: 'td.deadline > .plan .planned' },
  left: { name: _('Time left'), elements: 'td.deadline time' },
};

// The titles of the sections of the contents, which collapse them. Their rows may have other
// buttons, as the one that changes their deadline
const SECTION_BUTTONS = '[data-type="section"] .name button';

// Whether a click on a link opens it in another tab or window, which stays to the browser
function opensElsewhere(event) {
  return event.ctrlKey || event.metaKey || event.shiftKey || event.altKey;
}

// Shows the progress of each problem and page as a percentage and a bar: the grade of the logged
// user in this course, stored in the database, or 0, which is the percentage of the points of the
// problem that the last run earned with its passed test cases, or of the points of the questions
// of the page that the answers earned. Sections show the sum of the points of their problems and
// pages, and of their weights in a course that gives some, and sections and the whole course show
// the average of their grades weighed by the weight of each material, its points by default
// (weightedProgress() of progress.js).
// Problems whose points are not more than 0 (e.g. without test cases) weigh nothing and show no
// progress, and pages without questions have no points, as weighted_progress() of
// src/courses/material_points.py computes the progress in the exercises of the grade that the
// server shows in the summary of the course. The progress of the course shows after the title of
// its column and in the total row. Each percentage takes the color of its level (gradeLevel() of
// progress.js), or gray while the user has attempted none of its materials, so a 0 of nothing
// attempted does not look as a failure. A course whose concept map has concepts, or whose section
// has components of tasks in its assessment scheme, shows its contents in the Exercises tab, the
// Concepts tab has the concepts of the map with the assessments of the user, read only
// (ConceptTable of concept-table.js), and the Others tab the grades of the user in the tasks of
// those components (task_macros.html), with their dates in the time zone of the browser. The
// Concepts column has the concepts that each problem and page cites, whose links, also the ones of
// the information of a problem in the side panel, filter the contents by a concept. The user hides
// the columns and resizes the ones of the concepts and of the progress (TableColumns of
// table-columns.js)
class CourseManager {
  // The texts of each row of the contents that the search looks in, folded: its number and title,
  // and the code, name, and synonyms of each of its concepts, Map of HTMLTableRowElement to
  // { title: string, concepts: string[][] }
  static texts = new Map();

  // Timer that writes the search in the URL, number
  static urlTimer;

  static main() {
    const course = {
      element: document.getElementById('course_progress'),
      header: document.getElementById('exercises_progress'),
      weight: document.getElementById('course_weight'),
      level: 1,
      problems: [],
    };
    const groups = [course];
    // Sections that contain the current row, from the course to the innermost one
    const open = [course];
    document.querySelectorAll('.course .contents tbody tr').forEach((row) => {
      const level = Number(row.dataset.level);
      while (open.at(-1).level >= level) {
        open.pop();
      }
      // Indentation of the row, the same for level 6 and deeper as their titles stay <h6>
      row.style.setProperty('--depth', Math.min(level, 6) - 3);
      const element = row.querySelector('.progress');
      if (row.dataset.type === 'section') {
        const section = {
          element,
          points: row.querySelector('.points'),
          weight: row.querySelector('.weight'),
          level,
          problems: [],
        };
        groups.push(section);
        open.push(section);
      } else if (element.dataset.points) {
        // Materials without data-grade were not attempted (undefined)
        const { grade } = element.dataset;
        const problem = {
          grade: grade === undefined ? undefined : Number(grade),
          points: Number(element.dataset.points),
          weight: Number(element.dataset.weight),
        };
        open.forEach((group) => group.problems.push(problem));
        const score = problem.points > 0 ? problem.grade ?? 0 : null;
        CourseManager.show(element, score, grade !== undefined);
      }
    });
    groups.forEach(({
      element, header, points, weight, problems,
    }) => {
      if (points) {
        points.textContent = CourseManager.total(problems, 'points');
      }
      if (weight) {
        weight.textContent = CourseManager.total(problems, 'weight');
      }
      const progress = weightedProgress(problems);
      const attempted = someAttempted(problems);
      [element, header].filter(Boolean)
        .forEach((target) => CourseManager.show(target, progress, attempted));
    });
    CourseManager.restore();
    CourseManager.setupColumns();
    CourseManager.setupDateViews();
    CourseManager.setupDates();
    // A search shows its first rows, not the last problem, which it may hide, and another version
    // of the course the rows that the professor was seeing
    const position = CourseManager.takePosition();
    if (position === null && CourseManager.terms().length === 0) {
      CourseManager.scrollToMaterial();
    }
    document.querySelector('.course .contents').addEventListener('click', CourseManager.toggle);
    document.getElementById('toggle_all').addEventListener('click', CourseManager.toggleAll);
    CourseManager.setupVersions();
    CourseManager.setupSearch();
    if (position !== null) {
      window.scrollTo({ top: position, behavior: 'instant' });
    }
  }

  // The text of the sum of the values of a field (points or weight) of the materials that are more
  // than 0. They may have decimals, and their sum must not show the errors of floating point
  static total(materials, field) {
    const total = materials.reduce((sum, material) => sum + Math.max(material[field], 0), 0);
    return String(Math.round(total * 100) / 100);
  }

  // The menu of the columns, and the separators of the ones of the concepts and of the progress,
  // whose bar takes the width. They are at the start of the columns: the table is as wide as the
  // page, so the contents take the room that the others leave
  static setupColumns() {
    const table = document.querySelector('.course .contents');
    const em = parseFloat(getComputedStyle(table).fontSize) || 16;
    const resizable = {
      progress: {
        label: _('Width of the progress'),
        property: '--bar-width',
        edge: 'start',
        min: 0,
        max: () => MAX_BAR_WIDTH * em,
        width: () => {
          const cell = table.querySelector('td.progress[data-graded="true"]');
          return cell ? parseFloat(getComputedStyle(cell, '::before').width) || 0 : 0;
        },
      },
    };
    const concepts = table.querySelector('thead .concepts');
    if (concepts) {
      resizable.concepts = {
        label: _('Width of the concepts'),
        property: '--concepts-width',
        edge: 'start',
        min: MIN_CONCEPTS_WIDTH * em,
        max: () => MAX_CONCEPTS_SHARE * table.clientWidth,
        width: () => concepts.getBoundingClientRect().width,
      };
    }
    // eslint-disable-next-line no-new -- it listens to its menu and its separators
    new TableColumns(table, document.querySelector('.contents_tools .column_menu'), `${table.dataset.course}/columns`, resizable);
  }

  // The deadlines take the largest size that leaves enough room to the contents, again when the
  // width of their column changes: with the page, or with the columns that the user hides, shows,
  // or resizes. Their titles have the whole dates (material-dates.js). The professor of the section
  // that the page shows changes them (deadline-editor.js)
  static setupDates() {
    const table = document.querySelector('.course .contents');
    const header = table.querySelector('thead .name');
    if (!table.querySelector('thead .deadline')) {
      return;
    }
    if (table.dataset.deadlineUrl) {
      // eslint-disable-next-line no-new -- it listens to the deadlines of the table
      new DeadlineEditor(table);
    }
    const fit = () => {
      // The contents have no width while another tab of the page is selected
      if (header.offsetWidth === 0) {
        return;
      }
      const em = parseFloat(getComputedStyle(table).fontSize) || 16;
      DATE_SIZES.some(([size, width]) => {
        table.dataset.dateSize = size;
        return header.offsetWidth >= width * em;
      });
    };
    fit();
    new ResizeObserver(() => window.requestAnimationFrame(fit)).observe(header);
  }

  // The button of the header of the deadlines switches what they show (DATE_VIEWS), and its title
  // tells it. The browser remembers the choice for the course, and the page starts with it if it
  // has something to show, or else with the one of the server. The dates of the section may show
  // while there are none, because its professor sets them there
  static setupDateViews() {
    const button = document.getElementById('toggle_dates');
    if (!button) {
      return;
    }
    const table = button.closest('table');
    const views = Object.keys(DATE_VIEWS);
    const isEmpty = (view) => !table.querySelector(DATE_VIEWS[view].elements);
    const next = () => {
      const position = views.indexOf(table.dataset.dates);
      return [...views.slice(position + 1), ...views.slice(0, position)]
        .find((view) => view === 'section' || !isEmpty(view)) ?? table.dataset.dates;
    };
    const show = (view) => {
      table.dataset.dates = view;
      button.title = _('%(shown)s. Press to switch to: %(next)s', {
        shown: DATE_VIEWS[view].name, next: DATE_VIEWS[next()].name,
      });
    };
    const saved = window.localStorage.getItem(CourseManager.key('dates'));
    show(views.includes(saved) && !isEmpty(saved) ? saved : table.dataset.dates);
    button.addEventListener('click', () => {
      show(next());
      window.localStorage.setItem(CourseManager.key('dates'), table.dataset.dates);
    });
  }

  // The professor chooses what the page shows, the course as its last pull left it, or one of its
  // sections, with the links below the header of the course, or the one of the header of the
  // deadlines, which always opens the dates of the section. The page keeps the search and its
  // position, so they compare the same rows
  static setupVersions() {
    document.querySelectorAll('.course :is(.section_choice, th.deadline) a').forEach((link) => {
      link.addEventListener('click', (event) => {
        if (link.closest('th')) {
          window.localStorage.setItem(CourseManager.key('dates'), 'section');
        }
        if (opensElsewhere(event)) {
          return;
        }
        event.preventDefault();
        const url = CourseManager.searchUrl();
        const section = new URL(link.href).searchParams.get('section');
        if (section) {
          url.searchParams.set('section', section);
        } else {
          url.searchParams.delete('section');
        }
        window.sessionStorage.setItem(CourseManager.key('position'), window.scrollY);
        window.location.assign(url);
      });
    });
  }

  // The position of the page before the professor chose another version of the course, in pixels,
  // or null. It is used once, so a reload shows the page as always
  static takePosition() {
    const key = CourseManager.key('position');
    const position = Number.parseFloat(window.sessionStorage.getItem(key));
    window.sessionStorage.removeItem(key);
    return Number.isFinite(position) ? position : null;
  }

  // The filter of the contents applies while the user types (filter.js). The server fills the
  // search with the one of the URL, and the browser may restore its text when the user goes back
  // to the page, so the contents start filtered. The links of the concepts of this course filter
  // its contents without loading the page again
  static setupSearch() {
    document.querySelectorAll('.course .contents tbody tr').forEach((row) => {
      // The text of the name, without the information button of a problem
      const name = row.querySelector('.name');
      CourseManager.texts.set(row, {
        title: fold((name.querySelector(':scope > a') ?? name).textContent),
        concepts: [...row.querySelectorAll('.concepts .concept')].map((link) => [
          link.dataset.concept, link.textContent, ...JSON.parse(link.dataset.synonyms ?? '[]'),
        ].map((text) => fold(text).replaceAll('"', ''))),
      });
    });
    const form = document.getElementById('contents_search');
    setupPageFilter(form, () => {
      CourseManager.filter();
      CourseManager.keepUrl();
    });
    document.addEventListener('click', CourseManager.followConcept);
    if (CourseManager.terms().length > 0) {
      // The X of a search of the server shows from the start, but this search is new
      form.querySelector('.clear').hidden = true;
      CourseManager.filter();
    }
  }

  // The terms of the search of the contents, none if there is no search
  static terms() {
    return searchTerms(document.getElementById('contents_search'), CONCEPT_FIELDS);
  }

  // Writes the search in the URL once the user stops typing, so a reload or a link keeps it
  static keepUrl() {
    clearTimeout(CourseManager.urlTimer);
    CourseManager.urlTimer = setTimeout(() => {
      window.history.replaceState(null, '', CourseManager.searchUrl());
    }, URL_DELAY);
  }

  // The URL of the page with the search that the field has now
  static searchUrl() {
    const url = new URL(window.location.href);
    const { value } = document.querySelector('#contents_search input[type="search"]');
    if (value.trim()) {
      url.searchParams.set('q', value.trim());
    } else {
      url.searchParams.delete('q');
    }
    return url;
  }

  // A click on the link of a concept of this course, in its contents or in the side panel, writes
  // its search in the field and filters the contents, in their tab. Clicks that open the link in
  // another tab or window stay to the browser
  static followConcept(event) {
    const link = event.target.closest('a.concept');
    const url = link && new URL(link.href);
    if (!link || url.pathname !== window.location.pathname || opensElsewhere(event)) {
      return;
    }
    event.preventDefault();
    document.querySelector('.course tab-control')?.select(0);
    const form = document.getElementById('contents_search');
    form.querySelector('input[type="search"]').value = url.searchParams.get('q') ?? '';
    CourseManager.filter();
    CourseManager.keepUrl();
    form.scrollIntoView({ block: 'nearest' });
  }

  // Returns a function that tells whether a row has a term of the search, from its concepts and
  // the titles of the row and of the sections that contain it. A term of the field of the concepts
  // that is a whole code, name, or synonym of a concept of the course looks for that concept, not
  // for the others that contain it (concept:loop is not nested_loop). The other terms look in the
  // titles too
  static matcher() {
    const names = new Set([...CourseManager.texts.values()]
      .flatMap(({ concepts }) => concepts.flat()));
    return ({ field, text }, titles, concepts) => {
      const inConcepts = concepts.some((concept) => (field && names.has(text)
        ? concept.includes(text) : concept.some((name) => name.includes(text))));
      return !text || inConcepts || (!field && titles.some((title) => title.includes(text)));
    };
  }

  // Shows only the rows that have every term of the search (matcher()), ignoring case and accents,
  // in their number, title, or concepts, or in the titles of the sections that contain them, so a
  // section whose title matches shows all its rows, with the sections that contain them.
  // A search starts with every section expanded, and the sections that the user collapses during
  // it hide their rows of the search, without saving it. An empty search shows the contents again
  // with the sections that the user had collapsed
  static filter() {
    const terms = CourseManager.terms();
    const rows = document.querySelectorAll('.course .contents tbody tr');
    const buttons = document.querySelectorAll(SECTION_BUTTONS);
    // The X is shown while there is a search, so a hidden X means that this search is new
    const clearLink = document.querySelector('#contents_search .clear');
    if (clearLink.hidden || terms.length === 0) {
      buttons.forEach((button) => button.setAttribute('aria-expanded', true));
    }
    clearLink.hidden = terms.length === 0;
    document.getElementById('contents_empty').hidden = true;
    if (terms.length === 0) {
      rows.forEach((row) => { row.hidden = false; });
      CourseManager.restore();
      return;
    }
    const hasTerm = CourseManager.matcher();
    // Sections that contain the current row, as { row, level, title, inside, closed }: inside if
    // a section around it is collapsed, and closed if it is collapsed or inside
    const open = [];
    let found = false;
    rows.forEach((row) => {
      const level = Number(row.dataset.level);
      while (open.at(-1)?.level >= level) {
        open.pop();
      }
      const { title, concepts } = CourseManager.texts.get(row);
      const titles = [title, ...open.map((section) => section.title)];
      const matched = terms.every((term) => hasTerm(term, titles, concepts));
      const inside = open.at(-1)?.closed ?? false;
      row.hidden = !matched || inside;
      if (matched) {
        open.forEach((section) => { section.row.hidden = section.inside; });
        found = true;
      }
      if (row.dataset.type === 'section') {
        const collapsed = row.querySelector('button').getAttribute('aria-expanded') === 'false';
        open.push({
          row, level, title, inside, closed: inside || collapsed,
        });
      }
    });
    document.getElementById('contents_empty').hidden = found;
    CourseManager.showToggleAll();
  }

  // Clicking a section title hides or shows every row inside that section
  static toggle({ target }) {
    const button = target.closest(SECTION_BUTTONS);
    if (!button) {
      return;
    }
    const expanded = button.getAttribute('aria-expanded') === 'false';
    if (CourseManager.terms().length) {
      // During a search, the section shows or hides only its rows of the search
      button.setAttribute('aria-expanded', expanded);
      CourseManager.filter();
    } else {
      CourseManager.expand(button, expanded);
      CourseManager.save();
    }
  }

  // Clicking the Contents title collapses every section when one at least is expanded,
  // otherwise expands them all
  static toggleAll() {
    const buttons = document.querySelectorAll('[data-type="section"][data-level="3"] .name button');
    const expanded = ![...buttons].some((button) => button.getAttribute('aria-expanded') === 'true');
    if (CourseManager.terms().length) {
      buttons.forEach((button) => button.setAttribute('aria-expanded', expanded));
      CourseManager.filter();
    } else {
      buttons.forEach((button) => CourseManager.expand(button, expanded));
      CourseManager.save();
    }
  }

  static expand(button, expanded) {
    const header = button.closest('tr');
    const level = Number(header.dataset.level);
    button.setAttribute('aria-expanded', expanded);
    for (let row = header.nextElementSibling; row && Number(row.dataset.level) > level;
      row = row.nextElementSibling) {
      row.hidden = !expanded;
      // The button of the title of a section, never the information button of a problem
      row.querySelector('th.name button')?.setAttribute('aria-expanded', expanded);
    }
  }

  // Scrolls to the problem or page of the link that the user followed (#name, e.g. Return to the
  // course of a problem or a page), or else to the problem where the user ran new code last. The
  // sections that hide it are expanded. Names are compared as text, never used as selectors
  static scrollToMaterial() {
    const { lastProblem } = document.querySelector('.course .contents').dataset;
    const name = window.location.hash.slice(1) || lastProblem;
    const cell = [...document.querySelectorAll('.course .progress[data-material]')]
      .find((element) => element.dataset.material === name);
    if (!cell) {
      return;
    }
    const row = cell.closest('tr');
    // Sections before the row with a lower level contain it. Expanding the outermost collapsed
    // one shows every row inside it
    let level = Number(row.dataset.level);
    let collapsed = null;
    for (let header = row.previousElementSibling; header && level > 3;
      header = header.previousElementSibling) {
      if (Number(header.dataset.level) < level) {
        level = Number(header.dataset.level);
        const button = header.querySelector('button');
        if (button.getAttribute('aria-expanded') === 'false') {
          collapsed = button;
        }
      }
    }
    if (collapsed) {
      CourseManager.expand(collapsed, true);
      CourseManager.save();
    }
    row.scrollIntoView({ block: 'center' });
  }

  // Selects the tab of the fragment of the URL (#concepts, #others), or else Exercises, the first
  // one, whose fragments are the problems and pages to scroll to (scrollToMaterial()), also when
  // the fragment changes. The URL keeps the tab that the user chooses, without a fragment for
  // Exercises, so a reload shows it. Without concepts nor components of tasks, the page has no
  // tabs
  static setupTabs() {
    const tabControl = document.querySelector('.course tab-control');
    if (!tabControl) {
      return;
    }
    const showTab = () => {
      if (!tabControl.selectPanel(window.location.hash.slice(1))) {
        tabControl.selectedIndex = 0;
      }
    };
    showTab();
    window.addEventListener('hashchange', showTab);
    tabControl.addEventListener('change', ({ target }) => {
      if (target === tabControl) {
        const index = tabControl.selectedIndex;
        const url = new URL(window.location.href);
        url.hash = index > 0 ? tabControl.panelOf(index).id : '';
        window.history.replaceState(null, '', url);
      }
    });
    const conceptTable = document.getElementById('concept_table');
    if (conceptTable) {
      // eslint-disable-next-line no-new -- the table listens to its rows and its search
      new ConceptTable(conceptTable);
    }
    document.querySelectorAll('.course_tasks time[datetime]').forEach((time) => {
      time.textContent = localTime(time.dateTime);
    });
  }

  // The titles of the collapsed sections are kept in localStorage, one per line, by course
  static save() {
    const collapsed = document.querySelectorAll('[data-type="section"] [aria-expanded="false"]');
    const titles = [...collapsed].map((button) => button.textContent);
    window.localStorage.setItem(CourseManager.key('collapsed'), titles.join('\n'));
    CourseManager.showToggleAll();
  }

  // The Contents title shows its arrow expanded while any section is expanded
  static showToggleAll() {
    const expanded = document.querySelector('[data-type="section"] [aria-expanded="true"]') !== null;
    document.getElementById('toggle_all').setAttribute('aria-expanded', expanded);
  }

  static restore() {
    const titles = (window.localStorage.getItem(CourseManager.key('collapsed')) ?? '').split('\n');
    const buttons = [...document.querySelectorAll(SECTION_BUTTONS)];
    buttons.filter((button) => titles.includes(button.textContent))
      .forEach((button) => CourseManager.expand(button, false));
    CourseManager.save();
  }

  // The key of a value of this course in localStorage or sessionStorage
  static key(name) {
    return `${document.querySelector('.course .contents').dataset.course}/${name}`;
  }

  // Shows a percentage rounded half up, as the home page does, with its bar, in the color of its
  // level, gray if nothing was attempted, or a dash without bar nor level when nothing is graded
  // (null)
  static show(element, score, attempted = true) {
    const graded = score !== null;
    element.dataset.graded = graded;
    element.textContent = graded ? `${gradeText(score)}%` : '—';
    element.style.setProperty('--progress', `${Math.round(score ?? 0)}%`);
    if (graded) {
      element.dataset.gradeLevel = gradeLevel(score, attempted);
    } else {
      delete element.dataset.gradeLevel;
    }
  }
}

// The tabs start at once, so the one of the URL shows before the images of the page load
CourseManager.setupTabs();
// The translations that this module waits for may arrive after the page has loaded
if (document.readyState === 'complete') {
  CourseManager.main();
} else {
  window.addEventListener('load', CourseManager.main);
}
