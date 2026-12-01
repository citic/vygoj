""" Helpers of the forms of the frontend (WTForms) """
import wtforms

def choices(pairs) -> list:
    """ Return the options of a SelectField, RadioField, or SelectMultipleField from pairs of
    (value, label), e.g. the items of a dictionary of names. WTForms 3.4 removes the options given
    as tuples, so they are SelectChoice, which WTForms has since 3.3 """
    return [wtforms.SelectChoice(value, label) for value, label in pairs]
