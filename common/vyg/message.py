""" Generic message exchanged between the JS client and the Python servers """


class Message:
    """ All messages exchanged between the JS client and Python server are generic.
        Send { } as json_dict to init Message to empty fields """

    def __init__(self, json_dict:dict):
        """ Construct this object getting values from the given dictionary """
        # Valid actions: fetch_problem | lang_server | run
        self.action = json_dict.get('action', '')
        # Used when an error happens, and the rest of the message is invalid
        self.error = json_dict.get('error', '')
        # The programming language of the files
        self.language = json_dict.get('language', '')
        # The files of the solution as {name: code}, in the order of the tabs of the editor. The
        # first one is the main file, named by the backend (e.g. solution.c)
        self.files = json_dict.get('files', {})
        # Standard input and command line arguments that the user wrote to run the code, in
        # problems without test cases
        self.stdin = json_dict.get('stdin', '')
        self.args = json_dict.get('args', '')
        # Test cases that the user wrote, as [{args, stdin, stdout}, ...], run after the ones of
        # the problem. None if the message does not have them, which keeps the stored ones
        self.tests = json_dict.get('tests')
