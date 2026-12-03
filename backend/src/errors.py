""" Exceptions of a submission: rejected before it runs (InvalidSubmission), or stopped as soon as
its verdict is known (FailedSolution) """
import vyg

class InvalidSubmission(ValueError):
    """ The problem or solution received from the frontend is malformed or exceeds a limit. The
        message is safe to be returned to the frontend """

class FailedSolution(Exception):
    """ The solution failed, e.g. it does not compile or its time is over, so the run stops with
        that verdict. The message goes to the ExecutionResult, which the frontend shows """

    def __init__(self, result:vyg.ExecutionResult, status:vyg.Status, message:str):
        """ Set the status of the result, and append the message to its message. No other
            exception should be raised after this one, otherwise the result would reflect the last
            one """
        super().__init__(message)
        result.status = status
        result.message = vyg.append(result.message, message, '\n')
