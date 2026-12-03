""" The outputs of the commands run in the container, kept up to a limit of bytes """

# Bytes kept from the stdout and the stderr of each command beyond the expected ones of the test
# case (none for other commands), for the white space around them, which is not compared, and the
# part shown. Beyond them, an output keeps its first byte that is not white space (append())
MAX_OUTPUT_BYTES = 1024 * 1024
# Appended to a truncated output, so students know that their program wrote more
TRUNCATED_MARK = '\n(truncated)'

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
        # A character cut in the middle of its bytes is dropped
        return data[:limit].decode('utf-8', errors='ignore') + TRUNCATED_MARK
