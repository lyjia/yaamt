import traceback
from argparse import ArgumentError
from typing import Any

from fnmatch import fnmatchcase

import mutagen
from mutagen import MutagenError
from mutagen.easyid3 import EasyID3
from mutagen.easymp4 import EasyMP4, EasyMP4Tags
from mutagen.flac import FLAC
from mutagen.oggflac import OggFLAC
from mutagen.oggopus import OggOpus
from mutagen.oggspeex import OggSpeex
from mutagen.oggvorbis import OggVorbis

from models.tag_info import TagInfo
from util.const import KEY_DATE, KEY_BITRATE, KEY_CHANNELS, KEY_FORMAT, KEY_SAMPLE_RATE, KEY_LENGTH, KEY_BITS_PER_SAMPLE, \
    KEY_TOTAL_SAMPLES, ALL_TAGS, KEY_INITIAL_KEY, KEY_ALBUM, KEY_BPM, KEY_COMPOSER, KEY_COPYRIGHT, KEY_ENCODED_BY, \
    KEY_LYRICIST, KEY_LENGTH as KEY_LENGTH_TAG, KEY_MEDIA, KEY_MOOD, KEY_GROUPING, KEY_TITLE, KEY_VERSION, KEY_ARTIST, \
    KEY_ALBUM_ARTIST, KEY_CONDUCTOR, KEY_ARRANGER, KEY_DISC_NUMBER, KEY_ORGANIZATION, KEY_TRACK_NUMBER, KEY_AUTHOR, \
    KEY_ALBUM_ARTIST_SORT, KEY_ALBUM_SORT, KEY_COMPOSER_SORT, KEY_ARTIST_SORT, KEY_TITLE_SORT, KEY_ISRC, \
    KEY_DISC_SUBTITLE, KEY_LANGUAGE, KEY_GENRE, KEY_COMMENT, KEY_MUSICBRAINZ_RECORDING_ID, KEY_ACOUSTID_ID, \
    KEY_ACOUSTID_FINGERPRINT, KEY_ACOUSTID_SCORE, KEY_REPLAYGAIN_TRACK_GAIN, KEY_REPLAYGAIN_ALBUM_GAIN, \
    KEY_REPLAYGAIN_TRACK_PEAK, KEY_REPLAYGAIN_ALBUM_PEAK
from util.exceptions import SomethingsReallyFuckedUpException, InvalidFileError, MediaFileSaveError, \
    SAVE_ERROR_CAUSE_READ_ONLY
from util.logging import log
from .base import MetadataProviderBase

## Here is the list of easy key names and their mappings to ID3, from
# .venv/Lib/site-packages/mutagen/easyid3.py:
# for frameid, key in {
#     "TALB": "album",
#     "TBPM": "bpm",
#     "TCMP": "compilation",  # iTunes extension
#     "TCOM": "composer",
#     "TCOP": "copyright",
#     "TENC": "encodedby",
#     "TEXT": "lyricist",
#     "TLEN": "length",
#     "TMED": "media",
#     "TMOO": "mood",
#     "TIT1": "grouping",
#     "TIT2": "title",
#     "TIT3": "version",
#     "TPE1": "artist",
#     "TPE2": "albumartist",
#     "TPE3": "conductor",
#     "TPE4": "arranger",
#     "TPOS": "discnumber",
#     "TPUB": "organization",
#     "TRCK": "tracknumber",
#     "TOLY": "author",
#     "TSO2": "albumartistsort",  # iTunes extension
#     "TSOA": "albumsort",
#     "TSOC": "composersort",  # iTunes extension
#     "TSOP": "artistsort",
#     "TSOT": "titlesort",
#     "TSRC": "isrc",
#     "TSST": "discsubtitle",
#     "TLAN": "language",
# }.items():

# Register comment field with proper COMM frame handling
def comment_get(id3: Any, key: str) -> list:
    """Get comment from COMM frame(s) with empty description."""
    from mutagen.id3 import COMM
    for frame in id3.values():
        if isinstance(frame, COMM) and frame.desc == '':
            # Return the first COMM frame with empty description
            return list(frame.text) if frame.text else []
    return []

def comment_set(id3: Any, key: str, value: Any) -> None:
    """Set comment in COMM frame with empty description."""
    from mutagen.id3 import COMM, Encoding
    # Remove all existing COMM frames with empty description
    id3.delall('COMM:')
    # Add new COMM frame if value is provided
    if value:
        text_value = value[0] if isinstance(value, list) else str(value)
        if text_value:  # Only add if not empty
            id3.add(COMM(encoding=Encoding.UTF8, lang='eng', desc='', text=text_value))

def comment_delete(id3: Any, key: str) -> None:
    """Delete COMM frame with empty description."""
    id3.delall('COMM:')

# Initial key lives in TKEY. foobar2000 converts a FLAC 'INITIALKEY' field to a
# TXXX:INITIALKEY frame that nothing reads, so it goes stale (issue #89). Such
# alias frames are updated when the key is set and removed when it is deleted,
# but never created. Reads use TKEY only. mutagen matches TXXX descriptions
# case-sensitively, so both cases are listed (as with ReplayGain below).
_ID3_KEY_FRAME = 'TKEY'
_ID3_KEY_ALIAS_DESCS = ('INITIALKEY', 'INITIAL KEY')
_ID3_KEY_ALIAS_FRAMES = tuple(f'TXXX:{d}' for desc in _ID3_KEY_ALIAS_DESCS for d in (desc, desc.lower()))

def initial_key_get(id3: Any, key: str) -> list:
    return list(id3[_ID3_KEY_FRAME])  # KeyError when absent, as easy mode expects

def initial_key_set(id3: Any, key: str, value: list) -> None:
    from mutagen.id3 import TKEY, Encoding
    id3.delall(_ID3_KEY_FRAME)
    id3.add(TKEY(encoding=Encoding.UTF8, text=value))
    for alias in _ID3_KEY_ALIAS_FRAMES:
        if alias in id3:
            id3[alias].encoding = Encoding.UTF8
            id3[alias].text = value

def initial_key_delete(id3: Any, key: str) -> None:
    for frame in (_ID3_KEY_FRAME, *_ID3_KEY_ALIAS_FRAMES):
        id3.delall(frame)

EasyID3.RegisterKey(KEY_INITIAL_KEY, initial_key_get, initial_key_set, initial_key_delete)
EasyID3.RegisterKey(KEY_COMMENT, comment_get, comment_set, comment_delete)

# MusicBrainz Recording ID: Picard stores this in a UFID frame (canonical,
# binary) and additionally in a TXXX:MusicBrainz Track Id text frame for
# players that only read text frames. We read from either and write to both.
_MBID_OWNER = 'http://musicbrainz.org'
_MBID_TXXX_DESC = 'MusicBrainz Track Id'

def mbid_get(id3: Any, key: str) -> list:
    """Read the MusicBrainz Recording ID from UFID (preferred) or TXXX fallback.

    Raises KeyError when neither frame is present, matching mutagen's easy-mode
    contract so ``key in id3`` returns False for unset tags.
    """
    ufid = id3.get(f'UFID:{_MBID_OWNER}')
    if ufid is not None and ufid.data:
        try:
            return [ufid.data.decode('ascii')]
        except UnicodeDecodeError:
            pass
    txxx = id3.get(f'TXXX:{_MBID_TXXX_DESC}')
    if txxx is not None and txxx.text:
        values = [str(v) for v in txxx.text if v]
        if values:
            return values
    raise KeyError(key)

def mbid_set(id3: Any, key: str, value: Any) -> None:
    """Write the MusicBrainz Recording ID to both UFID and TXXX frames."""
    from mutagen.id3 import UFID, TXXX, Encoding
    text_value = value[0] if isinstance(value, list) else str(value)
    id3.delall(f'UFID:{_MBID_OWNER}')
    id3.delall(f'TXXX:{_MBID_TXXX_DESC}')
    if not text_value:
        return
    id3.add(UFID(owner=_MBID_OWNER, data=text_value.encode('ascii')))
    id3.add(TXXX(encoding=Encoding.UTF8, desc=_MBID_TXXX_DESC, text=text_value))

def mbid_delete(id3: Any, key: str) -> None:
    """Remove both the UFID and TXXX MusicBrainz Recording ID frames."""
    id3.delall(f'UFID:{_MBID_OWNER}')
    id3.delall(f'TXXX:{_MBID_TXXX_DESC}')

EasyID3.RegisterKey(KEY_MUSICBRAINZ_RECORDING_ID, mbid_get, mbid_set, mbid_delete)

# AcoustID identifiers live in TXXX frames using Picard's canonical
# descriptions. Vorbis/FLAC use lowercase keys of the same name, which
# easy-mode passes through directly so no extra Vorbis registration is needed.
EasyID3.RegisterTXXXKey(KEY_ACOUSTID_ID, 'Acoustid Id')
EasyID3.RegisterTXXXKey(KEY_ACOUSTID_FINGERPRINT, 'Acoustid Fingerprint')
# AcoustID match confidence. Not part of Picard's canonical set but
# follows the same TXXX/Vorbis naming convention so third-party tools can
# read it without guessing.
EasyID3.RegisterTXXXKey(KEY_ACOUSTID_SCORE, 'Acoustid Score')

# Canonical ReplayGain 2.0 tag bindings. ID3: we write lowercase TXXX
# descriptions (foobar2000 / r128gain / rsgain convention) but read both
# lowercase and uppercase variants since many taggers write uppercase
# descriptions (e.g. REPLAYGAIN_TRACK_GAIN). MP4: iTunes-style freeform
# atom under the com.apple.iTunes mean. FLAC/Vorbis require no
# registration — lowercase Vorbis comment keys pass through mutagen's
# native FLAC interface.
_REPLAYGAIN_TAGS = (
    KEY_REPLAYGAIN_TRACK_GAIN,
    KEY_REPLAYGAIN_ALBUM_GAIN,
    KEY_REPLAYGAIN_TRACK_PEAK,
    KEY_REPLAYGAIN_ALBUM_PEAK,
)


def _register_replaygain_txxx_key(key: str, desc: str) -> None:
    """Register an EasyID3 key that reads both lowercase and uppercase TXXX descriptions."""
    frame_lower = "TXXX:" + desc
    frame_upper = "TXXX:" + desc.upper()

    def getter(id3, _key):
        if frame_lower in id3:
            return list(id3[frame_lower])
        if frame_upper in id3:
            return list(id3[frame_upper])
        raise KeyError(key)

    def setter(id3, _key, value):
        # Remove any uppercase variant before writing lowercase
        if frame_upper in id3:
            del id3[frame_upper]
        enc = 0
        for v in value:
            if v and max(v) > '\x7f':
                enc = 3
                break
        id3.add(mutagen.id3.TXXX(encoding=enc, text=value, desc=desc))

    def deleter(id3, _key):
        if frame_lower in id3:
            del id3[frame_lower]
        if frame_upper in id3:
            del id3[frame_upper]

    EasyID3.RegisterKey(key, getter, setter, deleter)


for _rg_key in _REPLAYGAIN_TAGS:
    _register_replaygain_txxx_key(_rg_key, _rg_key)
    EasyMP4Tags.RegisterFreeformKey(_rg_key, _rg_key)

MUT_EASY_TAG_NAMES = ['album',
                      'bpm',
                      'compilation',
                      'composer',
                      'copyright',
                      'encodedby',
                      'lyricist',
                      'length',
                      'media',
                      'mood',
                      'grouping',
                      'title',
                      'version',
                      'artist',
                      'albumartist',
                      'conductor',
                      'arranger',
                      'discnumber',
                      'organization',
                      'tracknumber',
                      'author',
                      'albumartistsort',
                      'albumsort',
                      'composersort',
                      'artistsort',
                      'titlesort',
                      'isrc',
                      'discsubtitle',
                      'language',
                      KEY_DATE,  # native to EasyID3, Vorbis comments and EasyMP4
                      # added manually, above
                      KEY_INITIAL_KEY,
                      KEY_COMMENT,
                      KEY_MUSICBRAINZ_RECORDING_ID,
                      KEY_ACOUSTID_ID,
                      KEY_ACOUSTID_FINGERPRINT,
                      KEY_ACOUSTID_SCORE,
                      # doesnt appear in above comment for some reason?
                      'genre', #TODO: figure out why
                      # ReplayGain tags (registered with EasyID3 and EasyMP4Tags
                      # at module load). Included here so MediaFile recognises
                      # them as writable even on files that don't yet have them.
                      KEY_REPLAYGAIN_TRACK_GAIN,
                      KEY_REPLAYGAIN_ALBUM_GAIN,
                      KEY_REPLAYGAIN_TRACK_PEAK,
                      KEY_REPLAYGAIN_ALBUM_PEAK]

# This dictionary maps 'easy' mutagen tag names to the generic KEY_ constants.
# This is used to populate the `generic_tag_name` field in the TagInfo objects.
MUTAGEN_TO_GENERIC_MAP = {
    'album': KEY_ALBUM,
    'bpm': KEY_BPM,
    # 'compilation': KEY_COMPILATION, # No generic key for this yet
    'composer': KEY_COMPOSER,
    'copyright': KEY_COPYRIGHT,
    'encodedby': KEY_ENCODED_BY,
    # 'lyricist': KEY_LYRICIST, # No generic key for this yet
    # 'length': KEY_LENGTH_TAG, # This is a stream info key
    # 'media': KEY_MEDIA, # No generic key for this yet
    'mood': KEY_MOOD,
    'grouping': KEY_GROUPING,
    'title': KEY_TITLE,
    # 'version': KEY_VERSION, # No generic key for this yet
    'artist': KEY_ARTIST,
    'albumartist': KEY_ALBUM_ARTIST,
    # 'conductor': KEY_CONDUCTOR, # No generic key for this yet
    # 'arranger': KEY_ARRANGER, # No generic key for this yet
    'discnumber': KEY_DISC_NUMBER,
    # 'organization': KEY_ORGANIZATION, # No generic key for this yet
    'tracknumber': KEY_TRACK_NUMBER,
    # 'author': KEY_AUTHOR, # No generic key for this yet
    # 'albumartistsort': KEY_ALBUM_ARTIST_SORT, # No generic key for this yet
    # 'albumsort': KEY_ALBUM_SORT, # No generic key for this yet
    # 'composersort': KEY_COMPOSER_SORT, # No generic key for this yet
    # 'artistsort': KEY_ARTIST_SORT, # No generic key for this yet
    # 'titlesort': KEY_TITLE_SORT, # No generic key for this yet
    'isrc': KEY_ISRC,
    # 'discsubtitle': KEY_DISC_SUBTITLE, # No generic key for this yet
    'language': KEY_LANGUAGE,
    KEY_INITIAL_KEY: KEY_INITIAL_KEY,
    KEY_COMMENT: KEY_COMMENT,
    KEY_MUSICBRAINZ_RECORDING_ID: KEY_MUSICBRAINZ_RECORDING_ID,
    KEY_ACOUSTID_ID: KEY_ACOUSTID_ID,
    KEY_ACOUSTID_FINGERPRINT: KEY_ACOUSTID_FINGERPRINT,
    KEY_ACOUSTID_SCORE: KEY_ACOUSTID_SCORE,
    'genre': KEY_GENRE,
    KEY_DATE: KEY_DATE,
    # ReplayGain tags (ID3 TXXX / MP4 freeform / Vorbis comment — all map
    # identically to the same lowercase generic name).
    KEY_REPLAYGAIN_TRACK_GAIN: KEY_REPLAYGAIN_TRACK_GAIN,
    KEY_REPLAYGAIN_ALBUM_GAIN: KEY_REPLAYGAIN_ALBUM_GAIN,
    KEY_REPLAYGAIN_TRACK_PEAK: KEY_REPLAYGAIN_TRACK_PEAK,
    KEY_REPLAYGAIN_ALBUM_PEAK: KEY_REPLAYGAIN_ALBUM_PEAK,
}


# Containers whose tags are Vorbis comments: any key name can be written.
_VORBIS_COMMENT_TYPES = (FLAC, OggFLAC, OggOpus, OggSpeex, OggVorbis)

# Vorbis field names other software uses for a canonical field (issue #89).
# Most software reads 'INITIALKEY', but foobar2000 uses 'INITIAL KEY' and maps
# only that to ID3 TKEY when converting to MP3, so both are always written.
# Reads fall back to an alias when the canonical field is absent; deletes
# remove them all. Vorbis keys are case-insensitive; mutagen lowercases them.
_VORBIS_ALIASES = {
    KEY_INITIAL_KEY: ('initial key',),
}
_VORBIS_ALIAS_NAMES = {alias for aliases in _VORBIS_ALIASES.values() for alias in aliases}


def _easy_key_supported(setters: dict, key: str) -> bool:
    """True if an easy-mode setter table handles ``key``, including the
    wildcard entries such as 'replaygain_*_gain'."""
    return key in setters or any(fnmatchcase(key, pattern) for pattern in setters if '*' in pattern)


class MutagenProvider(MetadataProviderBase):
    """
    A concrete implementation of MetadataProvider that uses the mutagen library.

    WARNING:
    MutagenProvider uses mutagen's 'easy' mode to abstract tag names across metadata formats. Always favor augmenting easy mode (i.e. with `EasyID3.RegisterKey`) over trying to load a file's metadata using mutagen's 'raw' mode.
    """

    def __init__(self, file_path: str):
        self._file_path = file_path
        self._write_enabled = False
        self._audio = None

        try:
            self._audio = mutagen.File(file_path, easy=True)
            if self.is_readable():
                if self._audio == {}:
                    log.debug(f"No audio tags found in file {file_path}.")
                self._write_enabled = True
            # else: # I don't think we need to crash here
            #     raise InvalidFileError(f"{__class__.__name__} could not load {file_path}")

        except FileNotFoundError:
            log.error(f"Error: File not found at {file_path}")
            raise
        except mutagen.MutagenError as e:
            traceback.print_exc()
            log.error(f"{e.__class__.__name__} loading file {file_path}: {e}")
            raise

    def get_tag(self, key: str) -> list | None:
        # Note: ``not self._audio`` would be wrong here. mutagen's FileType defines
        # __len__ as the tag count, so an untagged file is falsy. Compare to None.
        if self._audio is None:
            return None

        for name in self._field_names(key):
            if name in self._audio:
                return self._audio[name]

        return None

    def set_tag(self, key: str, value: list) -> None:
        for name in self._field_names(key):
            self._audio[name] = value

    def delete_tag(self, key: str) -> None:
        for name in self._field_names(key):
            if name in self._audio:
                del self._audio[name]

    def _field_names(self, key: str) -> tuple[str, ...]:
        """``key`` followed by its alias field names in this file's format (Vorbis only)."""
        if isinstance(self._audio, _VORBIS_COMMENT_TYPES):
            return (key, *_VORBIS_ALIASES.get(key, ()))
        return (key,)

    def get_stream_info(self, key: str) -> Any:
        if self._audio is None:
            return None
        if key == KEY_BITRATE:
            return self._audio.info.bitrate
        elif key == KEY_LENGTH:
            return self._audio.info.length
        elif key == KEY_SAMPLE_RATE:
            return self._audio.info.sample_rate
        elif key == KEY_CHANNELS:
            return self._audio.info.channels
        elif key == KEY_BITS_PER_SAMPLE:
            return getattr(self._audio.info, 'bits_per_sample', None)
        elif key == KEY_TOTAL_SAMPLES:
            return round(self._audio.info.length * self._audio.info.sample_rate)
        elif key == KEY_FORMAT:
            return self._audio.info.pprint().split(',')[0]
        return None

    def available_internal_tags(self) -> list[TagInfo]:
        if self._audio is None:
            raise SomethingsReallyFuckedUpException("self._audio is None. This should not happen!")

        all_tag_keys = set(list(self._audio.keys())) | set(MUT_EASY_TAG_NAMES)
        if isinstance(self._audio, _VORBIS_COMMENT_TYPES):
            # Aliases are read and written through their canonical field.
            all_tag_keys -= _VORBIS_ALIAS_NAMES
        tag_infos = []

        for tag_name in sorted(list(all_tag_keys)):
            generic_name = MUTAGEN_TO_GENERIC_MAP.get(tag_name)
            tag_infos.append(TagInfo(internal_tag_name=tag_name, is_writable=self._supports_writing(tag_name),
                                     generic_tag_name=generic_name))

        return tag_infos

    def _supports_writing(self, key: str) -> bool:
        """
        Whether this file's container can store ``key`` through easy mode.
        Reported per file so editors only offer tags that will actually save.
        """
        if isinstance(self._audio, _VORBIS_COMMENT_TYPES):
            return True
        if isinstance(self._audio, EasyMP4):
            return _easy_key_supported(EasyMP4Tags.Set, key)
        if getattr(type(self._audio), 'ID3', None) is EasyID3:
            return _easy_key_supported(EasyID3.Set, key)
        # WAV, AIFF and other containers have no easy-mode wrapper: mutagen
        # hands back raw frames that easy-style writes cannot set (issue #74).
        return False

    def available_stream_info_keys(self) -> list[str]:
        return [KEY_BITRATE, KEY_LENGTH, KEY_SAMPLE_RATE, KEY_CHANNELS, KEY_BITS_PER_SAMPLE, KEY_TOTAL_SAMPLES,
                KEY_FORMAT]

    def is_readable(self) -> bool:
        """
        Should we attempt to read tags from this provider?
        """
        return self._audio is not None

    def reload(self) -> None:
        """
        Re-open the file via mutagen to pick up tag changes that landed on
        disk through a different MediaFile / provider instance. Called by
        ``MediaFile.invalidate_tag_cache``.
        """
        if not self._file_path:
            return
        try:
            self._audio = mutagen.File(self._file_path, easy=True)
        except Exception as e:
            log.warning(f"Failed to reload {self._file_path}: {e}")

    def is_writable(self) -> bool:
        return self._write_enabled

    def save(self) -> None:
        if not self._write_enabled or self._audio is None:
            # MediaFile.save already refuses read-only files; this is a fallback.
            log.error(f"Failed to save {self._file_path}: {SAVE_ERROR_CAUSE_READ_ONLY}")
            raise MediaFileSaveError(SAVE_ERROR_CAUSE_READ_ONLY)
        try:
            self._audio.save(self._file_path)
        except (MutagenError, OSError) as e:
            # mutagen wraps the OSError from opening the file as MutagenError(oserror).
            original = e
            if isinstance(e, MutagenError) and e.args and isinstance(e.args[0], OSError):
                original = e.args[0]
            if not isinstance(original, OSError):
                raise
            error = MediaFileSaveError.from_os_error(original)
            log.error(f"Failed to save {self._file_path}: {error.cause}")
            # Lazy %-formatting: the tag repr is only built when debug logging is on.
            log.debug("Raw save error for %s (tags: %r)", self._file_path, self._audio, exc_info=True)
            raise error from e
        log.debug(f"Successfully saved file: {self._file_path}")
