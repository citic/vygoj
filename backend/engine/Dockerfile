# Inherit the official Debian image as the base. The release is pinned for reproducible builds;
# rebuild the image regularly (make rebuild) to receive security updates, also in container.py
FROM debian:trixie
# make rebuild removes the old images with this label (common/docker.mk)
LABEL vygoj=engine

# Install development packages, and remove the package lists to reduce the image size
RUN apt-get update && \
    apt-get install -y \
    build-essential \
    checkstyle \
    clang \
    cpplint \
    default-jdk-headless \
    doxygen \
    gdb \
    linux-perf \
    python3 \
    python3-venv \
    time \
    valgrind \
    && rm -rf /var/lib/apt/lists/*

# Install the Alecci compiler from PyPI in a virtual environment, because Debian does not let pip
# install into the system Python. Its major version is fixed, so a rebuild gets its fixes but not
# changes that may break solutions. It links with the clang installed above
RUN python3 -m venv /opt/alecci && \
    /opt/alecci/bin/pip install --no-cache-dir 'alecci~=1.8' && \
    ln -s /opt/alecci/bin/alecci /usr/local/bin/alecci

# Future packages
    # libgmp-dev \
    # mpich \

# gdb counts the threads of solutions on its output. The kernel does not let other processes of a
# user inspect a program that the user cannot read, so an execute-only gdb keeps solutions from
# writing on its output through /proc/<pid>/fd, where they would forge lines of new threads
RUN chmod 0711 /usr/bin/gdb

# Create a non-root user to run students' solutions, without extra groups. The uid is fixed
# because the backend gives it the ownership of the copied files (STUDENT_UID in container.py)
RUN useradd -m -u 1000 -s /bin/bash student

# Switch to the student user
USER student
WORKDIR /home/student

# Use the UTF-8 locale that the C library of Debian includes, so that programs read and write the
# characters out of ASCII, e.g. Java in its arguments and outputs, which are ? without it
ENV LANG=C.UTF-8

# Set the default command to run a shell
CMD ["/bin/bash"]
