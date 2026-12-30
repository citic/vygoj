""" The import of the students of a study plan from a file (#256), the list of admitted students
that the registry office of the institution gives to the academic unit: a table with the student
code, name, and institutional email of each one, read as the class lists (courses/class_list.py),
whose other columns are ignored, and checked with the rules of the form of a student
(students/student_form.py). The file adds students, corrects the names and emails of the ones that
the institution has, by their codes, and moves the ones who are in another plan of the degree, but
never removes anybody. A file with any error imports nothing. See "Students of the degrees" in
design/readme.adoc """
import dataclasses

from flask_babel import gettext
from werkzeug.datastructures import MultiDict

from activity_log import log_event
from courses.class_list import ClassListError, ListedStudent, read_student_table
from db import commit_unique, db
from degrees.degree import StudyPlan
from students.institution_student import InstitutionStudent, link_accounts
from students.plan_student import MAX_PLAN_STUDENTS, PlanStudent, student_counts
from students.student_form import StudentForm
from table_file import TableFileError

# Columns that the file must have (COLUMNS of courses/class_list.py)
REQUIRED_COLUMNS = ('student_code', 'fullname', 'email')
# What the import does with a student: adds them to the plan, moves them from another plan of the
# degree, or corrects their name or email. The ones who exist do not change
NEW, MOVED, CHANGED, EXISTS = STATES = ('new', 'moved', 'changed', 'exists')

class StudentError(ValueError):
    """ A student of the file who cannot be imported. Its message is for the user """

@dataclasses.dataclass
class ImportedStudent:
    """ A student of the file """
    # What the file tells, checked, as {attribute of InstitutionStudent: value}
    values: dict
    # The student that the institution has with that code, or None
    student: InstitutionStudent | None
    # Their place in a plan of the degree, or None
    place: PlanStudent | None
    # The plan of the import
    plan: StudyPlan

    @property
    def state(self) -> str:
        """ Return what the import does with them, one of STATES """
        if self.place is None:
            return NEW
        if self.place.plan_id != self.plan.id:
            return MOVED
        return CHANGED if self.has_changes() else EXISTS

    def replaced(self, name: str) -> str | None:
        """ Return the value that the institution has now for the student if the file changes it, or
        None """
        old = self.student and getattr(self.student, name)
        return old if old != self.values[name] else None

    def has_changes(self) -> bool:
        """ Return whether the file corrects what the institution has for the student """
        return self.student is not None and self.student.values() != self.values

class StudentImport:
    """ The students of a file (read_students()) as the study plan would have them """

    def __init__(self, plan: StudyPlan, listed: list):
        self.plan = plan
        self.institution_id = plan.degree.institution_id
        codes = { code for student in listed for code in student.student_codes }
        emails = { student.email for student in listed }
        # The ones that the institution has with the codes and with the emails of the file
        stored = db.session.scalars(db.select(InstitutionStudent).where(
            InstitutionStudent.institution_id == self.institution_id,
            db.or_(InstitutionStudent.student_code.in_(codes),
                InstitutionStudent.email.in_(emails)))).all()
        self.by_code = { student.student_code: student for student in stored }
        self.by_email = { student.email: student for student in stored }
        self.places = { place.student_id: place for place in db.session.scalars(
            db.select(PlanStudent).where(PlanStudent.degree_id == plan.degree_id,
                PlanStudent.student_id.in_([student.id for student in stored]))) }
        # The students, as ImportedStudent, by their codes, and the errors, as the rows of
        # table_report of macros.html
        self.students, self.errors = {}, []
        self.emails = set()
        for student in listed:
            try:
                self.add(student)
            except StudentError as error:
                self.errors.append((student.line, ', '.join(student.student_codes), 'rejected',
                    str(error)))

    def with_state(self, state: str) -> list:
        """ Return the students in the given state, one of STATES, in the order of the file """
        return [imported for imported in self.students.values() if imported.state == state]

    def count_changes(self) -> int:
        """ Return how many students the import adds, moves, or corrects """
        return len(self.students) - len(self.with_state(EXISTS))

    def add(self, listed: ListedStudent):
        """ Add a student of the file, or raise StudentError """
        if len(listed.student_codes) > 1:
            raise StudentError(gettext('the list has two student codes for them, %(first)s and'
                ' %(second)s', first=listed.student_codes[0], second=listed.student_codes[1]))
        values = self.check(listed)
        code, email = values['student_code'], values['email']
        if code in self.students or email in self.emails:
            raise StudentError(gettext('a line before it has the same student code or email'))
        owner = self.by_email.get(email)
        if owner and owner.student_code != code:
            raise StudentError(gettext('another student of the institution, with the code %(code)s,'
                ' has this email', code=owner.student_code))
        student = self.by_code.get(code)
        self.students[code] = ImportedStudent(values, student,
            self.places.get(student.id) if student else None, self.plan)
        self.emails.add(email)

    @staticmethod
    def check(listed: ListedStudent) -> dict:
        """ Return the values of the student, valid, or raise StudentError with the first error of
        the form of a student """
        form = StudentForm(formdata=MultiDict({ 'student_code': ''.join(listed.student_codes),
            'fullname': listed.fullname, 'email': listed.email }), meta={ 'csrf': False })
        if not form.validate():
            field, errors = next(iter(form.errors.items()))
            raise StudentError(f'{form[field].label.text}: {errors[0]}')
        return form.data

    def store(self) -> bool:
        """ Add the new students to the plan, move the ones of the other plans of the degree, and
        correct their data, and log how many, never who they are. Return False if something
        changed meanwhile. The file must have no errors, and the units must be locked since it was
        read (find_for_change()) """
        new, moved = self.with_state(NEW), self.with_state(MOVED)
        count = student_counts(self.plan.unit).get(self.plan.id, 0) + len(new) + len(moved)
        if count > MAX_PLAN_STUDENTS:
            raise TableFileError(gettext('A study plan has at most %(count)d students.',
                count=MAX_PLAN_STUDENTS))
        corrected = [imported for imported in self.students.values() if imported.has_changes()]
        event = { 'action': 'import', 'plan_id': self.plan.id, 'students': len(new),
            'moved_students': len(moved), 'changed_students': len(corrected) }
        # The ones without an account get the one of their email, if any
        unlinked = [imported.student for imported in self.students.values()
            if imported.student and (imported.replaced('email') or not imported.student.user_id)]
        for imported in corrected:
            for name, value in imported.values.items():
                setattr(imported.student, name, value)
        for imported in moved:
            imported.place.plan_id = self.plan.id
        for imported in new:
            if imported.student is None:
                student = InstitutionStudent(institution_id=self.institution_id,
                    **imported.values)
                db.session.add(student)
                unlinked.append(student)
            else:
                student = imported.student
            db.session.add(PlanStudent(student=student, plan_id=self.plan.id,
                degree_id=self.plan.degree_id))
        link_accounts(self.institution_id, unlinked)
        if not commit_unique():
            return False
        log_event('plan_student', event)
        return True

def read_students(text: str) -> list:
    """ Return the students (ListedStudent) of the text of a file. Raise TableFileError if it has
    none, too many, or not the columns """
    try:
        students = read_student_table(text, REQUIRED_COLUMNS, MAX_PLAN_STUDENTS)
    except ClassListError as error:
        raise TableFileError(gettext('The file is not a table, or has more than %(count)d'
            ' students.', count=MAX_PLAN_STUDENTS)) from error
    if students is None:
        raise TableFileError(gettext('The table must have the names of its columns before the'
            ' students, and among them the student code, the name, and the email.'))
    if not students:
        raise TableFileError(gettext('The file has no students.'))
    return students
