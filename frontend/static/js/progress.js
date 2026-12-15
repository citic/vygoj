// Grades and progress of students, the percentages of the points of the problems and pages of a
// course that they earned, as the course page, the problem page, and the page of a section show
// them: rounded half up (the averages of the page of a section, to two decimals), in the color of
// their level (data-grade-level of site.css), and weighed
// by the points of their materials in the progress of a unit or of the course, as
// weighted_progress() of src/courses/material_points.py computes the total of the home page

// Levels of the grades, from the highest, with the lowest grade of each one: complete from 100,
// passed from 67.5, borderline from 57.5, and failed below it. A grade from 99.5 to less than 100
// shows 100 rounded, but it is passed, so it tells that it was not complete. GRADE_LEVELS of
// src/courses/material_points.py is the same
export const GRADE_LEVELS = {
  complete: 100,
  passed: 67.5,
  borderline: 57.5,
  failed: 0,
};

// Level of a progress where the student attempted nothing, a 0 that is not a failure (gray), as
// UNATTEMPTED of src/courses/material_points.py
export const UNATTEMPTED = 'unattempted';

// The level of the grade (a percentage), the first one of GRADE_LEVELS whose lowest grade it
// reaches, or UNATTEMPTED if the student attempted none of its materials (someAttempted())
export function gradeLevel(grade, attempted = true) {
  if (!attempted) {
    return UNATTEMPTED;
  }
  return Object.keys(GRADE_LEVELS).find((level) => grade >= GRADE_LEVELS[level]) ?? 'failed';
}

// Whether the student attempted some of the given materials, as [{ grade, points }], that weigh
// something: every run of a problem with points and every answer of a page with questions stores
// a grade, also 0, and the materials without one (undefined or null) were not attempted, as
// some_attempted() of src/courses/material_points.py
export function someAttempted(materials) {
  return materials.some(({ grade, points }) => points > 0 && grade !== undefined
    && grade !== null);
}

// The text of a grade, rounded half up to the decimals, as the server rounds it for the pages
// that it makes, with all the decimals, e.g. 71.50 for 71.4962 with 2
export function gradeText(grade, decimals = 0) {
  const scale = 10 ** decimals;
  return (Math.round(grade * scale) / scale).toFixed(decimals);
}

// The progress in the given materials, as [{ grade, points }], the percentage of their points that
// their grades earned, or null if their points do not sum more than 0. Materials whose points are
// not more than 0 weigh nothing, and materials without a grade (undefined) count as 0
export function weightedProgress(materials) {
  const weighing = materials.filter(({ points }) => points > 0);
  const total = weighing.reduce((sum, { points }) => sum + points, 0);
  const earned = weighing.reduce((sum, { grade, points }) => sum + (grade ?? 0) * points, 0);
  return total > 0 ? earned / total : null;
}

// Shows the grade in the element: its text, rounded to the decimals, with the suffix (e.g. '%'),
// and the level of the grade itself, not of its rounded text, or UNATTEMPTED if the student
// attempted nothing, or empty and without level for no grade (null)
export function showGrade(element, grade, { suffix = '', decimals = 0, attempted = true } = {}) {
  if (grade === null) {
    element.textContent = '';
    delete element.dataset.gradeLevel;
  } else {
    element.textContent = `${gradeText(grade, decimals)}${suffix}`;
    element.dataset.gradeLevel = gradeLevel(grade, attempted);
  }
}
