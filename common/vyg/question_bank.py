""" Banks of questions of pages """


class QuestionBank:
    """ A bank is a group of questions of a page (vyg.Question) that weigh the same, from which each
    student gets some drawn at random, e.g. 2 of 5 questions of 2 points with 3 attempts each. The
    frontend reads them from the page ([questions] blocks of AsciiDoc) """
    def __init__(self, json_dict: dict):
        """ Construct this object getting values from the given dictionary """
        # Title of the bank in HTML, or an empty text
        self.title = json_dict.get('title', '')
        # HTML before the first question, e.g. instructions
        self.intro = json_dict.get('intro', '')
        # Questions drawn for each student, at most the number of questions of the bank
        self.choose = json_dict.get('choose', 0)
        # Points of each question, so the bank weighs choose × points for every student
        self.points = json_dict.get('points', 1)
        # Attempts that students have to answer each question
        self.attempts = json_dict.get('attempts', 1)
        # True to shuffle the options of single choices for each student
        self.shuffle = json_dict.get('shuffle', False)
        # True to keep the right answers hidden when a student fails the last attempt
        self.hide_answers = json_dict.get('hide_answers', False)
        # True if the bank is a survey: its questions have no right answers nor points, and each
        # student answers them once, e.g. their opinion about a video
        self.survey = json_dict.get('survey', False)
        # True if the professor sees only the totals of the answers to the survey, never who gave
        # them
        self.anonymous = json_dict.get('anonymous', False)
        # The questions of the bank (vyg.Question), in the order of the page
        self.questions = []

    def calculate_total_points(self) -> float:
        """ Return the points of the bank for each student: the ones of its drawn questions """
        return self.choose * self.points
