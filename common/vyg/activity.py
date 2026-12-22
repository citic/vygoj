""" Materials that are graded """
from vyg.material import Material


class Activity(Material):
    """ An activity is a material that requires an action from the student and it is graded by
    professors or teaching assistants """

    def __init__(self, json_dict: dict, parent: Material):
        """ Construct this object getting values from the given dictionary """
        super().__init__(json_dict, parent)
        # Weight of the activity among the ones of its course, in the grade of the students, or
        # None to weigh its points (src/courses/material_points.py of the frontend)
        self.weight = json_dict.get('weight')
