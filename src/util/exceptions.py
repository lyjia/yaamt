import errno

class SomethingsReallyFuckedUpException(Exception):
    """Exception raised when something goes catastrophically wrong in the system."""
    pass

class InvalidFileError(Exception):
    """Exception raised when a file is invalid."""
    pass

class UnwritableTagsError(Exception):
    """Raised by MediaFile.save() when some staged tags have no provider that can
    write them. All other tags in the same save were written; ``tags`` names the
    ones that were not, so callers can keep exactly those staged."""

    def __init__(self, tags: list[str]):
        self.tags = list(tags)
        super().__init__(f"No metadata provider can write these tags for this file: {', '.join(self.tags)}")


# User-facing causes for OS errors raised while saving a file, keyed by errno.
# On Windows, Python maps both ERROR_ACCESS_DENIED and ERROR_SHARING_VIOLATION
# (file open in another program) to EACCES, so its cause covers both.
_SAVE_ERROR_CAUSE_LOCKED = "File is locked by another program or read-only"
_SAVE_ERROR_CAUSE_IN_USE = "File is in use by another program"
SAVE_ERROR_CAUSES: dict[int, str] = {
    errno.EACCES: _SAVE_ERROR_CAUSE_LOCKED,
    errno.EPERM: _SAVE_ERROR_CAUSE_LOCKED,
    errno.EROFS: "The drive or folder is read-only",
    errno.ENOSPC: "The disk is full",
    errno.ENOENT: "The file no longer exists; it was moved or deleted",
    errno.EBUSY: _SAVE_ERROR_CAUSE_IN_USE,
    errno.ETXTBSY: _SAVE_ERROR_CAUSE_IN_USE,
    errno.EIO: "The disk reported an error while writing",
}

SAVE_ERROR_CAUSE_READ_ONLY = "File was opened read-only"
# Last resort when the OS error carries no code and no text (e.g. a short read).
SAVE_ERROR_CAUSE_UNKNOWN = "The file could not be written"


class MediaFileSaveError(Exception):
    """Raised when writing a file's tags fails. ``str()`` is a short,
    user-facing ``cause``; ``original`` is the underlying exception, kept for
    logs and tests."""

    def __init__(self, cause: str, original: BaseException | None = None):
        self.cause = cause
        self.original = original
        super().__init__(cause)

    @classmethod
    def from_os_error(cls, exc: OSError) -> "MediaFileSaveError":
        """Map an OSError to a known cause, falling back to the OS's own
        short description, then to the exception text, then to a generic cause."""
        cause = SAVE_ERROR_CAUSES.get(exc.errno) or exc.strerror or str(exc) or SAVE_ERROR_CAUSE_UNKNOWN
        return cls(cause, exc)
