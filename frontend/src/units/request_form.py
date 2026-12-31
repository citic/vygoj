""" The forms of the requests of institutions (units/institution_request.py): the one of the
professor who asks for an institution, and the one of the administrator who rejects it """
import flask_wtf
import wtforms
from flask_babel import lazy_gettext
from wtforms import validators

from forms import clean_text
from units.institution_request import MAX_MESSAGE_LENGTH, MAX_REASON_LENGTH
from units.unit_form import InstitutionForm

class RequestForm(InstitutionForm):
    """ The institution that a professor asks for """
    message = wtforms.TextAreaField(lazy_gettext('Message'), filters=[clean_text],
        validators=[validators.Length(max=MAX_MESSAGE_LENGTH)],
        render_kw={ 'rows': 4, 'maxlength': MAX_MESSAGE_LENGTH })
    send = wtforms.SubmitField(lazy_gettext('Send request'))

    def values(self) -> dict:
        """ Return the values of the request (InstitutionRequest.send()) """
        return { 'name': self.name.data, 'acronym': self.acronym.data,
            'institution_type': self.institution_type.data, 'website': self.website.data,
            'message': self.message.data }

class RejectForm(flask_wtf.FlaskForm):
    """ Why an administrator rejects a request """
    reason = wtforms.TextAreaField(lazy_gettext('Reason'), filters=[clean_text],
        validators=[validators.DataRequired(), validators.Length(max=MAX_REASON_LENGTH)],
        render_kw={ 'rows': 4, 'maxlength': MAX_REASON_LENGTH })
