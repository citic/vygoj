import _ from '../i18n.js';
import ProgressTable from '../section/progress-table.js';

// The grades of the students of a study plan in its courses, in the Students tab of the page of an
// academic unit (student_macros.html): the table of the progress of the students of a section,
// with the terms of the plan and their courses instead of the units and the exercises
// (students/plan_progress.py), and the credits of the courses instead of the weights. Each cell
// has the last grade of the student in the course, dimmed while they take it, and its title tells
// the section. The averages count only the courses that the student finished: neither the ones that
// they did not take, nor the ones in progress, whose grade still grows. The names of the students
// are buttons that open the form that corrects their data or removes them (plan-students.js)
export default class PlanProgress extends ProgressTable {
  // The orientation and the widths are kept for each plan
  storageKey() {
    return `plan:${this.table.dataset.plan}:courses`;
  }

  // The section where the student got their grade in the course, { title: string,
  // current: boolean }, or undefined without a grade
  sectionOf(course, student) {
    return Object.hasOwn(student.attempts, course.name)
      ? this.sections[student.attempts[course.name]] : undefined;
  }

  // The average of a term counts as the one of a course
  counts(content, student) {
    const section = this.sectionOf(content, student);
    return content.unit || (section !== undefined && !section.current);
  }

  completeCell(cell, row, column) {
    const section = this.sectionOf(...this.pair(row, column));
    if (section) {
      cell.title = section.title;
      cell.toggleAttribute('data-current', section.current);
    }
  }

  // The addresses are the ones of unit_routes.py
  studentLabel(student) { // eslint-disable-line class-methods-use-this
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'open_form';
    button.dataset.form = 'plan_student_form';
    button.dataset.url = `/admin/plan-students/${student.id}`;
    button.dataset.values = JSON.stringify({
      student_code: student.short, fullname: student.long, email: student.email,
    });
    button.dataset.deleteUrl = `${button.dataset.url}/delete`;
    button.dataset.deleteQuestion = _(
      'Remove %(name)s from the study plan? Their account, enrollments, and grades are kept.',
      { name: student.long },
    );
    button.toggleAttribute('data-no-account', !student.hasAccount);
    return button;
  }

  header(item, axis) {
    const header = super.header(item, axis);
    if (item.type === 'student') {
      header.classList.add('student');
      header.title += `\n${item.email}`;
      if (!item.hasAccount) {
        header.title += `\n${_('Has not logged in yet')}`;
      }
    }
    return header;
  }
}
