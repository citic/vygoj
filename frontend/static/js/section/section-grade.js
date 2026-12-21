// The grade of a student in their section below their name, in their page for the professor of
// the section (section_student.html): its bar, its percentage, and the grades of its components,
// each one by its key (data-component), which the saves of the concepts (student-concepts.js) and
// of the tasks (task-grades.js) update with the grade that the server answers
import { showGrade } from '../concept-table.js';

// Shows the grade of the student in the section that the server answers (grade_summary() of
// section_grade.py)
export default function showSectionGrade({ text, level, components }) {
  const grade = document.getElementById('section_grade');
  grade.querySelector('progress').value = Number(text) || 0;
  const data = grade.querySelector('data');
  data.value = text;
  showGrade(data, { text, level });
  Object.entries(components).forEach(([key, value]) => {
    const cell = document.querySelector(`.grade_components [data-component="${CSS.escape(key)}"]`);
    if (cell) {
      showGrade(cell, value);
    }
  });
}
