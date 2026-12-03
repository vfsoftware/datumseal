"""Descriptor-based access control for an existing seen log's replacement."""
import ctypes
import errno
from functools import lru_cache
import os
import stat
import sys

_POSIX_ACL = "system.posix_acl_access"


@lru_cache(maxsize=1)
def _darwin_acl_api():
    library = ctypes.CDLL(None, use_errno=True)
    pointer = ctypes.c_void_p
    size = ctypes.c_ssize_t
    signatures = (
        ("acl_get_fd", pointer, (ctypes.c_int,)),
        ("acl_set_fd", ctypes.c_int, (ctypes.c_int, pointer)),
        ("acl_init", pointer, (ctypes.c_int,)),
        ("acl_free", ctypes.c_int, (pointer,)),
        ("acl_size", size, (pointer,)),
        ("acl_copy_ext", size, (pointer, pointer, size)),
        ("acl_copy_int", pointer, (pointer,)),
    )
    try:
        for name, result, arguments in signatures:
            function = getattr(library, name)
            function.restype = result
            function.argtypes = arguments
    except AttributeError as error:
        raise OSError("ACL API unavailable") from error
    return library


def _darwin_acl(fd):
    api = _darwin_acl_api()
    acl = api.acl_get_fd(fd)
    if not acl:
        if ctypes.get_errno() == errno.ENOENT:
            return None
        raise OSError("cannot read ACL")
    try:
        size = api.acl_size(acl)
        if size <= 0:
            raise OSError("cannot size ACL")
        data = ctypes.create_string_buffer(size)
        if api.acl_copy_ext(data, acl, size) != size:
            raise OSError("cannot serialize ACL")
        return data.raw
    finally:
        api.acl_free(acl)


def _set_darwin_acl(fd, data):
    api = _darwin_acl_api()
    acl = api.acl_init(0) if data is None else api.acl_copy_int(ctypes.create_string_buffer(data))
    if not acl:
        raise OSError("cannot load ACL")
    try:
        if api.acl_set_fd(fd, acl) != 0:
            raise OSError("cannot set ACL")
    finally:
        api.acl_free(acl)


def _linux_access(fd):
    # Ask explicitly for the POSIX ACL so an unsupported lookup cannot be
    # mistaken for an empty ACL. Include other visible access-control xattrs.
    access = {
        name: os.getxattr(fd, name)
        for name in os.listxattr(fd)
        if name != _POSIX_ACL and name.startswith(("system.", "security.", "trusted."))
    }
    try:
        access[_POSIX_ACL] = os.getxattr(fd, _POSIX_ACL)
    except OSError as error:
        if error.errno != errno.ENODATA:
            raise
    return access


def _access(fd):
    if sys.platform == "darwin":
        return _darwin_acl(fd)
    if sys.platform == "linux":
        return _linux_access(fd)
    raise OSError("access-control verification unavailable")


def protect_staging_directory(fd, device):
    """Verify that staged data can be created inside an isolated directory."""
    info = os.fstat(fd)
    if info.st_dev != device or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise OSError("private staging directory unavailable")
    if sys.platform == "darwin":
        # The new directory is still empty. Clear any inherited access before
        # creating files, and use this descriptor for the subsequent operations.
        if _darwin_acl(fd) is not None:
            _set_darwin_acl(fd, None)
        if _darwin_acl(fd) is not None:
            raise OSError("staging directory ACL remains")
    elif sys.platform == "linux":
        # POSIX ACL permissions for non-owners are bounded by the mode.
        _linux_access(fd)
    else:
        raise OSError("access-control verification unavailable")


def prepare_replacement(fd, temp_fd):
    """Read original access controls and keep inherited ACLs off staged data."""
    original = _access(fd)
    if sys.platform == "darwin":
        if _darwin_acl(temp_fd) is not None:
            _set_darwin_acl(temp_fd, None)
        if _darwin_acl(temp_fd) is not None:
            raise OSError("staging ACL remains")
    elif _POSIX_ACL in _linux_access(temp_fd):
        os.removexattr(temp_fd, _POSIX_ACL)
        if _POSIX_ACL in _linux_access(temp_fd):
            raise OSError("staging ACL remains")
    if stat.S_IMODE(os.fstat(temp_fd).st_mode) & 0o077:
        raise OSError("staging mode cannot be verified")
    return original


def _attributes(info):
    return info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode), getattr(info, "st_flags", 0)


def restore_access(temp_fd, info, original):
    """Set and read back access controls before the new inode is published."""
    temporary = os.fstat(temp_fd)
    if (temporary.st_uid, temporary.st_gid) != (info.st_uid, info.st_gid):
        os.fchown(temp_fd, info.st_uid, info.st_gid)

    current = _access(temp_fd)
    if current != original:
        if sys.platform == "darwin":
            _set_darwin_acl(temp_fd, original)
        else:
            for name in current.keys() | original.keys():
                if current.get(name) == original.get(name):
                    continue
                if name not in (_POSIX_ACL, "security.selinux"):
                    raise OSError("cannot preserve access-control attribute")
                if name in original:
                    os.setxattr(temp_fd, name, original[name])
                else:
                    os.removexattr(temp_fd, name)
    os.fchmod(temp_fd, stat.S_IMODE(info.st_mode))
    if _access(temp_fd) != original or _attributes(os.fstat(temp_fd)) != _attributes(info):
        raise OSError("replacement access controls differ")
