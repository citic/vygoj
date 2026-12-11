""" The materials that a worker loaded (problems and pages), with the files of their folders, up
to MAX_LOADED_MATERIALS_SIZE bytes of memory together """
import collections
import copy
import threading

from flask import current_app as app

import vyg

# Materials are shared by the threads of a gunicorn worker. The load lock prevents two threads from
# loading the same material at once, which would take its memory twice. The cache lock guards the
# cache of loaded materials, so the threads that use a loaded material do not wait for a slow load
_load_lock = threading.Lock()
_cache_lock = threading.Lock()

class MaterialCache:
    """ The materials that a worker loaded, with the files of their folders, up to
    MAX_LOADED_MATERIALS_SIZE bytes of memory together: the least recently used ones are dropped
    first, and loaded again from their folders when they are used. Courses keep their materials
    as their configuration files give them, and the cache keeps a loaded copy of each one, so a
    dropped copy stays whole for the requests that still use it """
    # Loaded copies by the material of the course, as {material: (copy, bytes)}, the least recently
    # used first. Each gunicorn worker is a separate process with its own cache
    loaded = collections.OrderedDict()
    # Bytes of the loaded copies together
    size = 0

    @staticmethod
    def load(material: vyg.Material, fill, measure) -> vyg.Material:
        """ Return a copy of the material of a course with the files of its folder loaded, from
        the cache, or else a new copy filled by fill(copy) and measured in bytes by measure(copy),
        which the cache keeps. The material of the course is not changed, and the copy must not be
        changed: other threads may be using it. Errors of fill() pass to the caller, and nothing
        is kept """
        loaded = MaterialCache.get(material)
        if loaded:
            return loaded
        with _load_lock:
            # Another thread may have loaded the material while this one waited for the lock
            loaded = MaterialCache.get(material)
            if not loaded:
                # The copy keeps the parent of the material, so it is still in its course
                parent = material.get_parent()
                loaded = copy.deepcopy(material, {id(parent): parent})
                fill(loaded)
                MaterialCache.put(material, loaded, measure(loaded))
        return loaded

    @staticmethod
    def get(material: vyg.Material) -> vyg.Material | None:
        """ Return the loaded copy of the material of a course, which becomes the most recently
        used, or None if the cache does not have it """
        with _cache_lock:
            entry = MaterialCache.loaded.get(material)
            if entry is None:
                return None
            MaterialCache.loaded.move_to_end(material)
            return entry[0]

    @staticmethod
    def put(material: vyg.Material, loaded: vyg.Material, size: int):
        """ Keep the loaded copy of the material of a course, which takes the given bytes, and
        drop the least recently used ones beyond MAX_LOADED_MATERIALS_SIZE. The newest one stays,
        even if it is larger """
        limit = app.config['MAX_LOADED_MATERIALS_SIZE']
        with _cache_lock:
            old = MaterialCache.loaded.pop(material, None)
            MaterialCache.size += size - (old[1] if old else 0)
            MaterialCache.loaded[material] = (loaded, size)
            while MaterialCache.size > limit and len(MaterialCache.loaded) > 1:
                _, (_, dropped) = MaterialCache.loaded.popitem(last=False)
                MaterialCache.size -= dropped

    @staticmethod
    def clear():
        """ Drop every loaded material, e.g. between tests """
        with _cache_lock:
            MaterialCache.loaded.clear()
            MaterialCache.size = 0
