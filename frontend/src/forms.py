""" Helpers of the forms of the frontend (WTForms) """
import wtforms

def choices(options) -> list:
    """ Return the options of a SelectField, RadioField, or SelectMultipleField from tuples of
    (value, label), e.g. the items of a dictionary of names, or of (value, label, attributes of the
    element). WTForms 3.4 removes the options given as tuples, so they are SelectChoice, which
    WTForms has since 3.3 """
    return [wtforms.SelectChoice(*option) for option in options]

def strip(text: str | None) -> str | None:
    """ Return the text without spaces at its ends, a filter of the texts of forms """
    return text.strip() if isinstance(text, str) else text

def none_if_empty(text: str | None) -> str | None:
    """ Return the text, or None for an empty one, a filter of optional names """
    return text or None
