""" The images, videos, audio, and subtitles of the folders of course repos, which problem
statements, pages, and the cards of courses show """
import io
import posixpath

import flask
from flask import current_app as app

import vyg
from content.material_folder import course_tree
from repos.git_repo import GitError
from repos.git_tree import join_path, normal_path

# Files of a course repo that browsers may get, by extension, with their media type. They are the
# images, videos, audio, and subtitles of the statements and pages. Other files, such as test cases
# or solutions, are never served. They are read from the version of the course in its professor
# repo into memory, up to MAX_MEDIA_FILE_SIZE bytes each (send_repo_file())
FILE_TYPES = {
    'avif': 'image/avif',
    'gif': 'image/gif',
    'jpeg': 'image/jpeg',
    'jpg': 'image/jpeg',
    'm4a': 'audio/mp4',
    'mp3': 'audio/mpeg',
    'mp4': 'video/mp4',
    'ogg': 'audio/ogg',
    'ogv': 'video/ogg',
    'png': 'image/png',
    'svg': 'image/svg+xml',
    'vtt': 'text/vtt',
    'webm': 'video/webm',
    'webp': 'image/webp',
}
# Seconds that browsers may keep a file of a course repo without asking for it again
FILE_MAX_AGE = 3600

def send_repo_file(course: vyg.Course, folder: str | None, filename: str,
        images_only: bool = False):
    """ Send the file of the given name, a path from the URL relative to the given folder of the
    repo of the course (a normal path, None if out of the repo), in the version of the course: an
    image, video, audio, or subtitles (FILE_TYPES), only an image if images_only. It must be a
    regular file inside the folder, so symbolic links are never followed, not even to another file
    of the folder, of up to MAX_MEDIA_FILE_SIZE bytes, which is read from git into memory. Otherwise
    abort with 404, or with 503 if git fails """
    relative = normal_path(filename)
    file_type = FILE_TYPES.get(posixpath.splitext(relative or '')[1][1:].lower(), '')
    if (folder is None or not relative or not file_type
            or (images_only and not file_type.startswith('image/'))):
        flask.abort(404)
    path = join_path(folder, relative)
    tree = course_tree(course)
    try:
        entry = tree.entry(path)
        if entry is None or entry.kind != 'file':
            flask.abort(404)
        if entry.size > app.config['MAX_MEDIA_FILE_SIZE']:
            app.logger.warning('%s of %s is larger than MAX_MEDIA_FILE_SIZE', path, course.name)
            flask.abort(404)
        content = tree.read(entry)
    except GitError:
        app.logger.exception('could not read %s of %s', path, course.name)
        flask.abort(503)
    # The id of the object of the file is its ETag: another content has another id. send_file
    # answers range requests, so students can jump to any second of a video
    return flask.send_file(io.BytesIO(content), mimetype=file_type, etag=entry.oid,
        max_age=FILE_MAX_AGE)
