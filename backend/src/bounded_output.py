""" The outputs of the commands run in the container, kept up to a limit of bytes """

# Bytes kept from the stdout and the stderr of each command beyond the expected ones of the test
# case (none for other commands), for the white space around them, which is not compared, and the
# part shown. Beyond them, an output keeps its first byte that is not white space (append())
MAX_OUTPUT_BYTES = 1024 * 1024
# Line that marks a part of an output that is not shown: appended to a truncated output, so
# students know that their program wrote more, and before a window that starts beyond its start
TRUNCATED_LINE = '(truncated)'
TRUNCATED_MARK = '\n' + TRUNCATED_LINE
# Lines before the first difference of a window, so students see where their output went astray
WINDOW_CONTEXT_LINES = 3

class BoundedOutput:
    """ The standard output or error of a command, read in chunks, of which limit bytes are kept.
        The rest is discarded, but its first byte that is not white space is kept: an output that
        goes on beyond the limit is longer than the expected output, which has fewer bytes than
        the limit, so it never equals it, and the white space at its end is ignored, as the
        comparison of outputs does """

    def __init__(self, limit:int = MAX_OUTPUT_BYTES):
        """ An empty output that keeps limit bytes """
        self.limit = limit
        # The bytes kept, followed by the first byte beyond the limit that is not white space
        self.data = bytearray()

    def append(self, chunk:bytes):
        """ Append the chunk of the output, which may be None or empty, e.g. when the command wrote
            only on the other output """
        if not chunk:
            return
        room = self.limit - len(self.data)
        if room > 0:
            self.data += chunk[:room]
            chunk = chunk[room:]
        # Once the byte beyond the limit is kept, the data is longer than the limit
        if len(self.data) == self.limit:
            rest = chunk.lstrip()
            if rest:
                self.data.append(rest[0])

    def text(self) -> str:
        """ Return the output decoded, without the white space around it. Student programs may
            write invalid UTF-8, which is replaced """
        return self.data.decode('utf-8', errors='replace').strip()

    @staticmethod
    def truncate(text:str, limit:int) -> str:
        """ Return the text cut to limit bytes of UTF-8 followed by TRUNCATED_MARK, or the text if
            it is not longer, e.g. an output shown to the student """
        data = text.encode('utf-8')
        if len(data) <= limit:
            return text
        return BoundedOutput._cut(data, limit)

    @staticmethod
    def window(output:str, expected:str, limit:int) -> tuple | None:
        """ Return the parts of an output and of the expected one, without the white space around
            them, that show their first difference, when the output is longer than limit bytes of
            UTF-8 and the difference is beyond the first half of them: (line, output part,
            expected part), where line is the number of the line of the outputs where both parts
            start. They start at the same byte: at the start of the line WINDOW_CONTEXT_LINES
            lines before the one of the difference, or in the middle of a long line, half the
            limit before the difference. Each part is a TRUNCATED_LINE followed by up to limit
            bytes, and TRUNCATED_MARK if they are cut. Return None for outputs that are equal, or
            that show their difference from their start (truncate()) """
        # The texts of a course repo may have lone surrogates, which become ? as the comparison
        # sees them
        data = output.strip().encode('utf-8', errors='replace')
        expected_data = expected.strip().encode('utf-8', errors='replace')
        if limit <= 0 or len(data) <= limit or data == expected_data:
            return None
        difference = BoundedOutput._common_prefix(data, expected_data)
        if difference < limit // 2:
            return None
        start = data.rfind(b'\n', 0, difference) + 1
        for _ in range(WINDOW_CONTEXT_LINES):
            if start == 0:
                break
            start = data.rfind(b'\n', 0, start - 1) + 1
        start = max(start, difference - limit // 2)
        # Both parts start at a whole character, the same in both before the difference: a byte
        # that continues a character (10xxxxxx in UTF-8) moves the start to the first one
        while start > 0 and data[start] & 0xC0 == 0x80:
            start -= 1
        if start == 0:
            return None
        line = data.count(b'\n', 0, start) + 1
        return (line,) + tuple(TRUNCATED_LINE + '\n' + BoundedOutput._cut(part[start:], limit)
                for part in (data, expected_data))

    @staticmethod
    def _cut(data:bytes, limit:int) -> str:
        """ Return the data decoded and cut to limit bytes, followed by TRUNCATED_MARK if it is
            longer """
        if len(data) <= limit:
            return data.decode('utf-8', errors='replace')
        # A character cut in the middle of its bytes is dropped
        return data[:limit].decode('utf-8', errors='ignore') + TRUNCATED_MARK

    @staticmethod
    def _common_prefix(data:bytes, other:bytes) -> int:
        """ Return the count of bytes at the start of data that other has too. Halves of the
            data are compared, so it takes a few comparisons of large blocks in C, instead of a
            loop over each byte in Python """
        low, high = 0, min(len(data), len(other))
        while low < high:
            middle = (low + high + 1) // 2
            if data[low:middle] == other[low:middle]:
                low = middle
            else:
                high = middle - 1
        return low
