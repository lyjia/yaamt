from datetime import datetime

NOT_AVAILABLE = "N/A"
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600


# Python
def human_readable_size(num_bytes: int | float | None,
                        decimal_places: int = 2,
                        *,
                        binary: bool = True) -> str:
    """
    Turn a byte count into a readable string such as '2.14 MB' or '1.9 GiB'.

    Parameters
    ----------
    num_bytes : int | float | None
        The size in **bytes**.  If None or a false-y value, 'N/A' is returned.
    decimal_places : int, default 2
        How many digits to show after the decimal point.
    binary : bool, default True
        • True  – use powers of 1024 and IEC suffixes (B, KiB, MiB, GiB …)
        • False – use powers of 1000 and SI  suffixes (B, KB, MB, GB …)

    Returns
    -------
    str
        A readable representation of the size.
    """
    if not num_bytes:  # covers None, 0, 0.0, ""
        return NOT_AVAILABLE

    base = 1024 if binary else 1000
    suffixes = (
        ["B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB", "ZiB", "YiB"]
        if binary
        else
        ["B", "KB", "MB", "GB", "TB", "PB", "EB", "ZB", "YB"]
    )

    size = float(num_bytes)
    i = 0
    while size >= base and i < len(suffixes) - 1:
        size /= base
        i += 1

    formatted_size = format(size, f",.{decimal_places}f")
    return f"{formatted_size} {suffixes[i]}"


def human_readable_timestamp(timestamp: float | None) -> str:
    """
    Convert a timestamp to a human-readable string using system's locale settings.

    Parameters
    ----------
    timestamp : float | None
        Unix timestamp (seconds since epoch). If None or false-y value, 'N/A' is returned.

    Returns
    -------
    str
        A readable representation of the timestamp using system locale.
    """
    if not timestamp:  # covers None, 0, 0.0
        return NOT_AVAILABLE

    return datetime.fromtimestamp(timestamp).strftime("%c")


def human_readable_duration(seconds: float | None) -> str:
    """
    Convert a duration in seconds to an 'HH:MM:SS' clock readout, such as '00:05:42'.

    Fractional seconds are truncated, so 342.75 gives '00:05:42'. Hours are
    zero-padded to two digits and grow past two digits when needed.

    Parameters
    ----------
    seconds : float | None
        The duration in seconds. If None or negative, 'N/A' is returned.

    Returns
    -------
    str
        The clock readout.
    """
    if seconds is None or seconds < 0:
        return NOT_AVAILABLE

    whole_seconds = int(seconds)
    hours, remainder = divmod(whole_seconds, SECONDS_PER_HOUR)
    minutes, secs = divmod(remainder, SECONDS_PER_MINUTE)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"
