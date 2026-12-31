""" The pages of the requests of institutions (units/institution_request.py). A professor sends
theirs, corrects it, or discards it, and sees in the list of institutions whether it was rejected,
and why. The administrators see there the pending ones, and accept or reject each one in its page,
which tells who sent it and what they could do as the head of the institution. See "Requests of
institutions" in design/readme.adoc """
import flask
from flask_babel import gettext

from activity_log import log_event
from db import db
from units.academic_unit import AcademicUnit, has_same_name, lock_units, log_staff, update_staff
from units.institution_request import InstitutionRequest, may_request
from units.request_form import RejectForm, RequestForm
from units.unit_controller import UnitController
from units.unit_professor import own_units
from users import User, require_admin

class RequestController:
    """ Answers the requests of the pages of the requests of institutions """

    @staticmethod
    def edit():
        """ Show the form of the request of the logged professor, with the one that they sent, if
        any, or store it, pending of an administrator """
        user_id = RequestController.require_professor()
        form = RequestForm(obj=InstitutionRequest.of_user(user_id))
        if form.validate_on_submit():
            form.check_name(AcademicUnit())
            if not form.errors:
                request_id = InstitutionRequest.send(user_id, form.values())
                db.session.commit()
                RequestController.log('send', db.session.get(InstitutionRequest, request_id))
                flask.flash(gettext('Request sent. This page will show %(name)s when an'
                    ' administrator accepts it, or why they reject it.', name=form.name.data),
                    'success')
                return RequestController.list_page()
        return flask.render_template('institution_request.html', it={
            'title': gettext('Request an institution'),
            'user': flask.session.get('user'),
            'form': form,
            'breadcrumbs': [UnitController.institutions_link()],
        })

    @staticmethod
    def discard():
        """ Delete the request of the logged professor, pending or rejected """
        own_request = InstitutionRequest.of_user(RequestController.require_professor())
        if own_request:
            db.session.delete(own_request)
            db.session.commit()
            RequestController.log('discard', own_request)
            flask.flash(gettext('Request of %(name)s discarded.', name=own_request.name),
                'warning')
        return RequestController.list_page()

    @staticmethod
    def review(request_id: int):
        """ Show the pending request of the given id to an administrator """
        require_admin()
        return RequestController.show(RequestController.find(request_id), RejectForm())

    @staticmethod
    def accept(request_id: int):
        """ Make the institution of the pending request of the given id, headed by its professor,
        who joins the staff, unless somebody else has its name, or the professor lost their account
        or their role """
        require_admin()
        # Nobody adds an institution with the same name meanwhile
        lock_units()
        request = RequestController.find_read(request_id)
        requester = request.requester
        error = None
        if requester.status != 'active' or 'professor' not in requester.roles:
            error = gettext('%(user)s is not an active professor anymore, so the institution cannot'
                ' be theirs.', user=requester.fullname or requester.username)
        elif has_same_name(request.name, None):
            error = gettext('Another institution has this name.')
        if error:
            flask.flash(error, 'error')
            return RequestController.show(request, RejectForm(formdata=None))
        unit = AcademicUnit(head=requester, course_prefixes=[], campus='', campus_code=0,
            **request.values())
        db.session.add(unit)
        db.session.delete(request)
        db.session.flush()
        changes = update_staff([requester])
        db.session.commit()
        RequestController.log('accept', request, unit_id=unit.id)
        log_event('academic_unit', { 'action': 'add', 'unit_id': unit.id, **unit.values() })
        log_staff(changes)
        return UnitController.saved(unit)

    @staticmethod
    def reject(request_id: int):
        """ Reject the pending request of the given id with the reason of the form, which its
        professor sees in the list of institutions """
        require_admin()
        request, form = RequestController.find_read(request_id), RejectForm()
        if not form.validate_on_submit():
            return RequestController.show(request, form)
        request.reject_reason = form.reason.data
        db.session.commit()
        RequestController.log('reject', request)
        flask.flash(gettext('Request of %(name)s rejected.', name=request.name), 'warning')
        return RequestController.list_page()

    @staticmethod
    def require_professor() -> int:
        """ Return the id of the logged professor, or stop the request with 403 if the user does not
        ask for institutions """
        user_id = User.logged_id() if may_request() else None
        if user_id is None:
            flask.abort(403)
        return user_id

    @staticmethod
    def find(request_id: int, lock: bool = False) -> InstitutionRequest:
        """ Return the pending request of the given id, or go back to the list of institutions if
        there is none, e.g. because another administrator answered it """
        request = InstitutionRequest.find_pending(request_id, lock)
        if request is None:
            flask.flash(gettext('That request is not pending anymore: another administrator'
                ' answered it, or its professor discarded it.'), 'warning')
            flask.abort(RequestController.list_page())
        return request

    @staticmethod
    def find_read(request_id: int) -> InstitutionRequest:
        """ Return the pending request of the given id, locked, for an administrator who answers it,
        or show it again if its professor changed it after the administrator read it """
        request = RequestController.find(request_id, lock=True)
        if flask.request.form.get('version') != request.version():
            flask.flash(gettext('The professor changed the request while you were reading it.'
                ' Review it again.'), 'warning')
            flask.abort(flask.redirect(flask.url_for('review_institution_request',
                request_id=request.id)))
        return request

    @staticmethod
    def show(request: InstitutionRequest, form: RejectForm):
        """ Show a pending request to an administrator, with where its professor works and what they
        head, and the form that rejects it """
        requester = request.requester
        return flask.render_template('institution_review.html', it={
            'title': gettext('Request of %(name)s', name=request.full_name()),
            'user': flask.session.get('user'),
            'request': request,
            'works_in': [place.unit for place in own_units(requester.id)],
            'heads': db.session.scalars(db.select(AcademicUnit).filter_by(head_id=requester.id)
                .order_by(AcademicUnit.id)).all(),
            'form': form,
            'breadcrumbs': [UnitController.institutions_link()],
        })

    @staticmethod
    def list_page():
        """ Go to the requests of the list of institutions """
        return flask.redirect(flask.url_for('get_institutions', _anchor='requests'))

    @staticmethod
    def log(action: str, request: InstitutionRequest, **data):
        """ Log what the user did with the request """
        log_event('institution_request', { 'action': action, 'request_id': request.id, **data,
            **request.values() })
