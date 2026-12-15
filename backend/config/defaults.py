# Default configuration of the backend. It loads this file, and then config/config.py (git-ignored),
# which only needs the settings of each server that differ from these. A setting in config.py
# replaces the whole value of this file. Keep this file complete and valid: the code reads every
# setting from it without fallback values, and the backend does not start if one is not valid. The
# address and port where the server listens, the runs that it judges at the same time, and its
# workers are HOST, PORT, RUNS, and WORKERS in its Makefile

# Limits of the runs that this backend judges. GET /status reports them, and each frontend compares
# them with its own config.py when it starts: the backend rejects the runs larger than its sizes,
# and cuts the outputs and the times to its other limits, so a frontend with larger values shows an
# error to its administrators, and one with smaller values a warning. The defaults are the ones of
# the frontend (frontend/config/defaults.py), so keep the same values in both
# Sizes of problems and solutions, in bytes of UTF-8 (each character takes 1 to 4 bytes), and
# counts, with the names of the frontend. Each one must be an integer greater than 0
# Test cases of a problem: how many, and their arguments, inputs, and expected outputs and errors
# together
MAX_PROBLEM_TESTS = 64
MAX_PROBLEM_SIZE = 16 * 1024 * 1024
# Solutions of students: how many files, the size of each file, which also bounds the arguments of
# every test case, the input and the arguments of a run, and each field of the test cases of the
# student, the size of a solution with its input, arguments, and test cases, and how many test
# cases the student adds to the ones of the problem
MAX_SOLUTION_FILES = 32
MAX_SOLUTION_FILE_SIZE = 16 * 1024
MAX_SOLUTION_SIZE = 1024 * 1024
MAX_SOLUTION_TESTS = 32
# Largest max_output_size: the bytes of the standard output and error of each visible test case, and
# of the compiler output, sent back (ABS_MAX_OUTPUT_SIZE of the frontend). Outputs are compared
# complete before they are cut, from their start, or around their first difference with the
# expected ones, which are sent with them
MAX_SHOWN_OUTPUT_SIZE = 16 * 1024
# Largest max_duration of a test case, and max_total_duration of a submission, in seconds
# (ABS_MAX_RUN_DURATION and ABS_MAX_TOTAL_DURATION of the frontend). Larger values are lowered to
# them. Each one must be a number greater than 0
MAX_RUN_DURATION = 10
MAX_TOTAL_DURATION = 60
