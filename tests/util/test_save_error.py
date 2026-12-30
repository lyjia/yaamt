import errno

import pytest

from util.exceptions import MediaFileSaveError, SAVE_ERROR_CAUSES, SAVE_ERROR_CAUSE_UNKNOWN


@pytest.mark.parametrize("code, cause", [
    (errno.EACCES, "File is locked by another program or read-only"),
    (errno.EPERM, "File is locked by another program or read-only"),
    (errno.EROFS, "The drive or folder is read-only"),
    (errno.ENOSPC, "The disk is full"),
    (errno.ENOENT, "The file no longer exists; it was moved or deleted"),
    (errno.EBUSY, "File is in use by another program"),
    (errno.ETXTBSY, "File is in use by another program"),
    (errno.EIO, "The disk reported an error while writing"),
])
def test_known_errno_maps_to_cause(code, cause):
    original = OSError(code, "raw os text", "/music/track.mp3")
    error = MediaFileSaveError.from_os_error(original)
    assert error.cause == cause
    assert str(error) == cause
    assert error.original is original


def test_unlisted_errno_falls_back_to_strerror():
    assert errno.EMFILE not in SAVE_ERROR_CAUSES
    error = MediaFileSaveError.from_os_error(OSError(errno.EMFILE, "Too many open files", "/music/track.mp3"))
    assert str(error) == "Too many open files"


def test_error_without_errno_falls_back_to_message():
    error = MediaFileSaveError.from_os_error(OSError("something odd"))
    assert str(error) == "something odd"


def test_error_without_errno_or_text_falls_back_to_generic_cause():
    """mutagen raises a bare IOError on a short read; never show an empty cause."""
    assert str(MediaFileSaveError.from_os_error(OSError())) == SAVE_ERROR_CAUSE_UNKNOWN
