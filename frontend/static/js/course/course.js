import '../components/tab-control.js';
import ConceptTable, { localTime } from '../concept-table.js';
import { fold, searchWords, setupPageFilter } from '../filter.js';
import {
  gradeLevel, gradeText, someAttempted, weightedProgress,
} from '../progress.js';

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
// those components (task_macros.html), with their dates in the time zone of the browser
class CourseManager {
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
    CourseManager.scrollToMaterial();
    document.querySelector('.course .contents').addEventListener('click', CourseManager.toggle);
    document.getElementById('toggle_all').addEventListener('click', CourseManager.toggleAll);
    CourseManager.setupSearch();
  }

  // The text of the sum of the values of a field (points or weight) of the materials that are more
  // than 0. They may have decimals, and their sum must not show the errors of floating point
  static total(materials, field) {
    const total = materials.reduce((sum, material) => sum + Math.max(material[field], 0), 0);
    return String(Math.round(total * 100) / 100);
  }

  // The filter of the contents applies while the user types (filter.js). The browser may restore
  // the text of the search when the user goes back to the page, so the contents start filtered
  static setupSearch() {
    setupPageFilter(document.getElementById('contents_search'), CourseManager.filter);
    if (CourseManager.words().length > 0) {
      CourseManager.filter();
    }
  }

  // The folded words of the search of the contents, none if there is no search
  static words() {
    return searchWords(document.getElementById('contents_search'));
  }

  // Shows only the rows whose number and title contain every word of the search, ignoring case and
  // accents, with the sections that contain them, and every row of a section whose title matches.
  // A search starts with every section expanded, and the sections that the user collapses during
  // it hide their rows of the search, without saving it. An empty search shows the contents again
  // with the sections that the user had collapsed
  static filter() {
    const words = CourseManager.words();
    const rows = document.querySelectorAll('.course .contents tbody tr');
    const buttons = document.querySelectorAll('[data-type="section"] button');
    // The X is shown while there is a search, so a hidden X means that this search is new
    const clearLink = document.querySelector('#contents_search .clear');
    if (clearLink.hidden || words.length === 0) {
      buttons.forEach((button) => button.setAttribute('aria-expanded', true));
    }
    clearLink.hidden = words.length === 0;
    document.getElementById('contents_empty').hidden = true;
    if (words.length === 0) {
      rows.forEach((row) => { row.hidden = false; });
      CourseManager.restore();
      return;
    }
    // Sections that contain the current row, as { row, level, matched, inside, closed }: inside if
    // a section around it is collapsed, and closed if it is collapsed or inside
    const open = [];
    let found = false;
    rows.forEach((row) => {
      const level = Number(row.dataset.level);
      while (open.at(-1)?.level >= level) {
        open.pop();
      }
      // The text of the name, without the information button of a problem
      const name = row.querySelector('.name');
      const title = fold((name.querySelector(':scope > a') ?? name).textContent);
      const matched = open.some((section) => section.matched)
        || words.every((word) => title.includes(word));
      const inside = open.at(-1)?.closed ?? false;
      row.hidden = !matched || inside;
      if (matched) {
        open.forEach((section) => { section.row.hidden = section.inside; });
        found = true;
      }
      if (row.dataset.type === 'section') {
        const collapsed = row.querySelector('button').getAttribute('aria-expanded') === 'false';
        open.push({
          row, level, matched, inside, closed: inside || collapsed,
        });
      }
    });
    document.getElementById('contents_empty').hidden = found;
    CourseManager.showToggleAll();
  }

  // Clicking a section title hides or shows every row inside that section
  static toggle({ target }) {
    const button = target.closest('[data-type="section"] button');
    if (!button) {
      return;
    }
    const expanded = button.getAttribute('aria-expanded') === 'false';
    if (CourseManager.words().length) {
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
    const buttons = document.querySelectorAll('[data-type="section"][data-level="3"] button');
    const expanded = ![...buttons].some((button) => button.getAttribute('aria-expanded') === 'true');
    if (CourseManager.words().length) {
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
    window.localStorage.setItem(CourseManager.key(), titles.join('\n'));
    CourseManager.showToggleAll();
  }

  // The Contents title shows its arrow expanded while any section is expanded
  static showToggleAll() {
    const expanded = document.querySelector('[data-type="section"] [aria-expanded="true"]') !== null;
    document.getElementById('toggle_all').setAttribute('aria-expanded', expanded);
  }

  static restore() {
    const titles = (window.localStorage.getItem(CourseManager.key()) ?? '').split('\n');
    const buttons = [...document.querySelectorAll('[data-type="section"] button')];
    buttons.filter((button) => titles.includes(button.textContent))
      .forEach((button) => CourseManager.expand(button, false));
    CourseManager.save();
  }

  static key() {
    return `${document.querySelector('.course .contents').dataset.course}/collapsed`;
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
window.addEventListener('load', CourseManager.main);
