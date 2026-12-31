import pytest
from typing import Any
from unittest.mock import Mock, patch
from PySide6.QtCore import QEventLoop, QDeadlineTimer
from models import EditManager
from models import MediaFile
from pathlib import Path
import shutil
import tempfile
import threading
from util.const import KEY_REMIXER, PROJECT_ROOT, KEY_TAG_INTERNAL, KEY_TAG_GENERIC, KEY_VALUE, KEY_PROVIDER
from util.logging import log
from util.const import IN_GITHUB_RUNNER

@pytest.fixture
def temp_media_file_factory():
    """
    Fixture that returns a factory function to create a MediaFile instance
    from a fixture file, copied to a temporary location.
    """
    temp_files = []

    def _factory(fixture_name, enable_write=False):
        source_file = PROJECT_ROOT / "tests" / "fixtures" / "metadata" / fixture_name
        temp_dir = Path(tempfile.mkdtemp())
        temp_path = temp_dir / source_file.name
        shutil.copy(source_file, temp_path)
        media_file = MediaFile(str(temp_path), enable_write=enable_write)
        temp_files.append(temp_path)
        return media_file

    yield _factory

    # Clean up temporary files after tests
    for f in temp_files:
        if f.exists():
            shutil.rmtree(f.parent)


# A real easy-mode key on the MP3 fixtures. Raw frame ids such as 'TIT2' are
# not writable through easy mode, so stage_change rightly refuses them.
INTERNAL_TAG = 'mood'


def stage_unwritable_tag(edit_manager: EditManager, media_file: MediaFile, tag: str, value: Any) -> None:
    """Stage a tag the file cannot store, bypassing stage_change's guard. Simulates
    the file changing on disk between staging and saving, the one way an
    unwritable tag can still reach MediaFile.save()."""
    with patch.object(media_file, 'can_write_tag', return_value=True):
        edit_manager.stage_change([media_file], tag, value)


class DummyMediaFile:
    def __init__(self, file_path):
        self._file_path = file_path
        self._file_id = hash(file_path)

    @property
    def file_id(self):
        return self._file_id


class TestEditManager:
    """Comprehensive test suite for the EditManager class."""

    def setup_method(self):
        """Set up test fixtures before each test method."""
        # Reset the singleton instance for each test
        EditManager._instance = None
        self.edit_manager = EditManager()
        # Register a dummy media file for tests that require it
        # Create a temporary copy of the file to write to.
        source_file = PROJECT_ROOT / "tests" / "fixtures" / "metadata" / "sample_dtmf_unicode.mp3"
        self.temp_media_path = Path(tempfile.mkdtemp()) / source_file.name
        shutil.copy(source_file, self.temp_media_path)
        self.dummy_media_file = MediaFile(str(self.temp_media_path), enable_write=True)
        self.edit_manager.register_media_files([self.dummy_media_file])

    def teardown_method(self):
        """Clean up after each test method."""
        # Clean up after each test method.
        # Reset the singleton instance
        EditManager._instance = None
        # Clean up the temporary directory
        if hasattr(self, 'temp_media_path') and self.temp_media_path.parent.exists():
            shutil.rmtree(self.temp_media_path.parent)

    def test_singleton_behavior(self):
        """Test that EditManager is a proper singleton."""
        # Create another instance
        edit_manager2 = EditManager()

        # Verify they are the same instance
        assert self.edit_manager is edit_manager2

        # Verify initialization only happens once
        assert self.edit_manager._initialized is True

    def test_initial_state(self):
        """Test the initial state of the EditManager."""
        # Verify initial autosave state
        assert self.edit_manager.autosave is True

        # Verify no staged changes initially
        assert self.edit_manager.has_staged_changes() is False
        assert self.edit_manager._staged_changes == {}
        assert self.edit_manager.get_staged_changes_for_file(DummyMediaFile('nonexistent.mp3')) == {KEY_TAG_GENERIC: {},
                                                                                                    KEY_TAG_INTERNAL: {}}

    def test_autosave_property_getter(self):
        """Test the autosave property getter."""
        assert self.edit_manager.autosave is True

    def test_autosave_property_setter_changes_value(self):
        """Test that setting autosave property changes the internal value."""
        self.edit_manager._autosave = False
        emitted_data = []
        self.edit_manager.autosave_changed.connect(emitted_data.append)

        # Set autosave to True
        self.edit_manager.set_autosave(True)
        assert self.edit_manager.autosave is True

        # Verify signal was emitted
        assert len(emitted_data) == 1
        assert emitted_data[0] is True

    def test_autosave_property_setter_no_signal_when_unchanged(self):
        """Test that setting autosave to the same value doesn't emit signal."""
        # Set initial value
        self.edit_manager._autosave = True

        emitted_data = []
        self.edit_manager.autosave_changed.connect(emitted_data.append)

        # Set the same value again
        self.edit_manager.autosave = True

        # Verify no signal was emitted
        assert len(emitted_data) == 0

    def test_autosave_property_setter_signal_emission(self):
        """Test that autosave_changed signal is emitted when value changes."""
        self.edit_manager._autosave = False
        emitted_data = []
        self.edit_manager.autosave_changed.connect(emitted_data.append)

        # Test True -> False -> True transitions
        self.edit_manager.set_autosave(True)
        assert len(emitted_data) == 1
        assert emitted_data[0] is True

        self.edit_manager.set_autosave(False)
        assert len(emitted_data) == 2
        assert emitted_data[1] is False

        self.edit_manager.set_autosave(True)
        assert len(emitted_data) == 3
        assert emitted_data[2] is True

    def test_stage_change_single_file_single_tag(self):
        """Test staging a change for a single file and single tag."""
        emitted_data = []
        self.edit_manager.staged_changes_exist.connect(emitted_data.append)

        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'New Title')

        # Verify the change was staged
        assert self.dummy_media_file.file_id in self.edit_manager._staged_changes
        assert self.edit_manager._staged_changes[self.dummy_media_file.file_id][KEY_TAG_GENERIC]['title'] == 'New Title'
        assert self.edit_manager._staged_changes[self.dummy_media_file.file_id][KEY_TAG_INTERNAL] == {}

        # Verify helper methods work correctly
        assert self.edit_manager.get_staged_value_for_file(self.dummy_media_file, 'title') == 'New Title'
        assert self.edit_manager.get_staged_value_for_file(self.dummy_media_file, 'title',
                                                           is_internal_tag=False) == 'New Title'

        # Verify has_staged_changes returns True
        assert self.edit_manager.has_staged_changes() is True

        # Verify signal was emitted
        assert len(emitted_data) == 1
        assert emitted_data[0] is True

    def test_stage_change_multiple_files_same_tag(self, temp_media_file_factory):
        """Test staging a change for multiple files with the same tag."""
        emitted_data = []
        self.edit_manager.staged_changes_exist.connect(emitted_data.append)

        media_file1 = temp_media_file_factory('sample_dtmf_ansi.mp3')
        media_file2 = temp_media_file_factory('sample_dtmf_nometa.flac')
        media_file3 = temp_media_file_factory('sample_dtmf_original.flac')
        media_files = [media_file1, media_file2, media_file3]
        self.edit_manager.register_media_files(media_files)
        self.edit_manager.stage_change(media_files, 'artist', 'New Artist')

        # Verify changes were staged for all files
        for media_file in media_files:
            assert media_file.file_id in self.edit_manager._staged_changes
            assert self.edit_manager._staged_changes[media_file.file_id][KEY_TAG_GENERIC]['artist'] == 'New Artist'
            assert self.edit_manager._staged_changes[media_file.file_id][KEY_TAG_INTERNAL] == {}

        # Verify signal was emitted
        assert len(emitted_data) == 1
        assert emitted_data[0] is True

    def test_stage_change_single_file_multiple_tags(self):
        """Test staging multiple changes for a single file."""
        emitted_data = []
        self.edit_manager.staged_changes_exist.connect(emitted_data.append)

        # Stage first change
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'New Title')

        # Stage second change
        self.edit_manager.stage_change([self.dummy_media_file], 'artist', 'New Artist')

        # Verify both changes were staged
        assert self.edit_manager._staged_changes[self.dummy_media_file.file_id][KEY_TAG_GENERIC]['title'] == 'New Title'
        assert self.edit_manager._staged_changes[self.dummy_media_file.file_id][KEY_TAG_GENERIC][
                   'artist'] == 'New Artist'
        assert self.edit_manager._staged_changes[self.dummy_media_file.file_id][KEY_TAG_INTERNAL] == {}

        # Verify signal was emitted for each stage_change call
        assert len(emitted_data) == 2
        assert emitted_data[0] is True
        assert emitted_data[1] is True

    def test_stage_change_overwrites_existing_value(self):
        """Test that staging a change overwrites existing staged value."""
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'Old Title')
        assert self.edit_manager._staged_changes[self.dummy_media_file.file_id][KEY_TAG_GENERIC]['title'] == 'Old Title'

        # Stage new value for same file and tag
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'New Title')
        assert self.edit_manager._staged_changes[self.dummy_media_file.file_id][KEY_TAG_GENERIC]['title'] == 'New Title'

    def test_stage_change_different_files_different_tags(self, temp_media_file_factory):
        """Test staging changes for different files and different tags."""
        media_file1 = temp_media_file_factory('sample_dtmf_ansi.mp3')
        media_file2 = temp_media_file_factory('sample_dtmf_nometa.flac')
        self.edit_manager.register_media_files([media_file1, media_file2])

        self.edit_manager.stage_change([media_file1], 'title', 'Title 1')
        self.edit_manager.stage_change([media_file2], 'artist', 'Artist 2')
        self.edit_manager.stage_change([media_file1], 'album', 'Album 1')

        expected = {
            media_file1.file_id: {
                KEY_TAG_GENERIC: {'title': 'Title 1', 'album': 'Album 1'},
                KEY_TAG_INTERNAL: {}
            },
            media_file2.file_id: {
                KEY_TAG_GENERIC: {'artist': 'Artist 2'},
                KEY_TAG_INTERNAL: {}
            }
        }
        assert self.edit_manager._staged_changes == expected

    def test_stage_change_empty_file_paths(self):
        """Test staging changes with empty file paths list."""
        emitted_data = []
        self.edit_manager.staged_changes_exist.connect(emitted_data.append)

        self.edit_manager.stage_change([], 'title', 'New Title')

        # Verify no changes were staged
        assert self.edit_manager._staged_changes == {}
        assert self.edit_manager.has_staged_changes() is False

        # Verify signal was emitted (signal is emitted regardless of file paths)
        assert len(emitted_data) == 1
        assert emitted_data[0] is False

    @pytest.mark.skipif(IN_GITHUB_RUNNER, reason="Crashes in github runner with: Fatal Python error: Aborted, test_edit_manager.py, line 16 in qapp")
    def test_commit_changes_clears_staged_changes(self, temp_media_file_factory, qapp):
        """Test that commit_changes clears all staged changes."""
        emitted_data = []
        self.edit_manager.staged_changes_exist.connect(emitted_data.append)

        # enable_write=True: read-only MediaFiles make every save raise, and
        # failed files (correctly) keep their staged changes now.
        media_file1 = temp_media_file_factory('sample_dtmf_ansi.mp3', enable_write=True)
        media_file2 = temp_media_file_factory('sample_dtmf_nometa.flac', enable_write=True)
        self.edit_manager.register_media_files([media_file1, media_file2])

        # Stage some changes
        self.edit_manager.stage_change([media_file1], 'title', 'New Title')
        self.edit_manager.stage_change([media_file2], 'artist', 'New Artist')
        assert self.edit_manager.has_staged_changes() is True

        # Commit changes
        loop = QEventLoop()
        self.edit_manager.commit_finished.connect(loop.quit)
        self.edit_manager.commit_failed.connect(lambda errors: pytest.fail(f"Commit failed with errors: {errors}"))
        self.edit_manager.commit_failed.connect(loop.quit)
        self.edit_manager.commit_changes()
        loop.exec()
        assert self.edit_manager.wait_for_pending_commit()
        qapp.processEvents()

        # Verify staged changes were cleared
        assert self.edit_manager._staged_changes == {}
        assert self.edit_manager.has_staged_changes() is False

        # Verify signal was emitted (2 staging calls + 1 reset call)
        assert len(emitted_data) == 3
        assert emitted_data[0] is True
        assert emitted_data[1] is True
        assert emitted_data[2] is False

    def test_edit_staged_during_commit_is_committed_afterwards(self, temp_media_file_factory, qapp):
        """Autosave on: an edit staged while a commit is running must not stay
        staged until quit (issue #84, finding M5). The finished handler starts
        a follow-up commit."""
        media_file1 = temp_media_file_factory('sample_dtmf_ansi.mp3', enable_write=True)
        media_file2 = temp_media_file_factory('sample_dtmf_nometa.flac', enable_write=True)
        self.edit_manager.register_media_files([media_file1, media_file2])
        self.edit_manager.commit_failed.connect(lambda errors: pytest.fail(f"Commit failed: {errors}"))

        # Hold the commit thread inside the first file's save so the second
        # edit is staged after the commit took its snapshot of staged changes.
        in_save, release_save = threading.Event(), threading.Event()
        original_save = media_file1.save

        def gated_save(changes):
            original_save(changes)
            in_save.set()
            assert release_save.wait(5)
        media_file1.save = gated_save

        self.edit_manager.stage_change([media_file1], 'title', 'First')
        assert self.edit_manager.commit_changes() is True
        assert in_save.wait(5)
        # Commit is in flight: this call is refused but must be remembered.
        self.edit_manager.stage_change([media_file2], 'artist', 'Second')
        assert self.edit_manager.commit_changes() is False
        release_save.set()

        deadline = QDeadlineTimer(5000)
        while self.edit_manager.has_staged_changes() and not deadline.hasExpired():
            self.edit_manager.wait_for_pending_commit()
            qapp.processEvents()
        assert self.edit_manager.has_staged_changes() is False
        assert MediaFile(media_file2.file_path).get_tag_simple('artist') == 'Second'

    def test_partial_save_reports_and_discards_unwritable_tags(self, temp_media_file_factory):
        """Issue #79: an unwritable generic tag is reported as an error, then
        discarded: retrying could never succeed. The writable tags are saved."""
        media_file = temp_media_file_factory('sample_dtmf_original.flac', enable_write=True)
        self.edit_manager.register_media_files([media_file])
        self.edit_manager.stage_change([media_file], 'title', 'Written')
        stage_unwritable_tag(self.edit_manager, media_file, KEY_REMIXER, 'Someone')

        report = self.edit_manager.commit_changes_sync()

        # Partly written files count as written so views refresh them, and
        # are also reported as failed.
        assert report.saved_file_ids == [media_file.file_id]
        assert list(report.failed) == [media_file.file_id]
        assert len(report.errors) == 1 and KEY_REMIXER in report.errors[0]
        assert not self.edit_manager.has_staged_changes()
        assert MediaFile(media_file.file_path).get_tag_simple('title') == 'Written'

    def test_commit_changes_no_changes_staged(self):
        """Test commit_changes when no changes are staged."""
        emitted_data = []
        self.edit_manager.staged_changes_exist.connect(emitted_data.append)

        # Commit without any staged changes
        self.edit_manager.commit_changes()

        # Verify state remains unchanged
        assert self.edit_manager._staged_changes == {}
        assert self.edit_manager.has_staged_changes() is False

        # Verify signal was emitted (reset_changes always emits signal)
        assert len(emitted_data) == 1
        assert emitted_data[0] is False

    def test_failed_save_keeps_staged_changes(self):
        """A failed write must not discard the user's staged edits.

        Regression: _save_changes_impl used to clear ALL staged changes even
        when a file's save raised, silently losing the edit.
        """
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'Keep Me')

        with patch.object(self.dummy_media_file, 'save', side_effect=OSError("disk full")):
            report = self.edit_manager.commit_changes_sync()

        assert report.saved_file_ids == []
        assert len(report.errors) == 1
        assert self.edit_manager.get_staged_value_for_file(self.dummy_media_file, 'title') == 'Keep Me'
        assert self.edit_manager.has_staged_changes() is True

        # A later, successful save picks the retained edit back up.
        report = self.edit_manager.commit_changes_sync()
        assert report.saved_file_ids == [self.dummy_media_file.file_id]
        assert report.failed == {}
        assert report.errors == []
        assert self.edit_manager.has_staged_changes() is False

    def test_partial_failure_keeps_only_failed_files_staged(self, temp_media_file_factory):
        """When one of several files fails, only that file stays staged."""
        ok_file = temp_media_file_factory('sample_dtmf_ansi.mp3', enable_write=True)
        bad_file = temp_media_file_factory('sample_dtmf_nometa.flac', enable_write=True)
        self.edit_manager.register_media_files([ok_file, bad_file])

        self.edit_manager.stage_change([ok_file], 'title', 'Written')
        self.edit_manager.stage_change([bad_file], 'title', 'Retained')

        with patch.object(bad_file, 'save', side_effect=OSError("disk full")):
            report = self.edit_manager.commit_changes_sync()

        assert report.saved_file_ids == [ok_file.file_id]
        # Failures are keyed by file id; errors keep the "<path>: <message>" form.
        assert report.failed == {bad_file.file_id: "disk full"}
        assert report.errors == [f"{bad_file.file_path}: disk full"]
        assert self.edit_manager.get_staged_value_for_file(ok_file, 'title') is None
        assert self.edit_manager.get_staged_value_for_file(bad_file, 'title') == 'Retained'

    def test_threaded_save_failure_signals_keep_their_payloads(self, temp_media_file_factory):
        """File > Save Changes reports through signals. Their payloads are what
        the main window's error dialog and row refresh read, so they must keep
        their shape: files_written gets the written ids, commit_failed the
        "<path>: <message>" strings, and commit_finished does not fire."""
        ok_file = temp_media_file_factory('sample_dtmf_ansi.mp3', enable_write=True)
        bad_file = temp_media_file_factory('sample_dtmf_nometa.flac', enable_write=True)
        self.edit_manager.register_media_files([ok_file, bad_file])
        self.edit_manager.stage_change([ok_file], 'title', 'Written')
        self.edit_manager.stage_change([bad_file], 'title', 'Retained')

        written, failed, finished = [], [], []
        self.edit_manager.files_written.connect(written.append)
        self.edit_manager.commit_failed.connect(failed.append)
        self.edit_manager.commit_finished.connect(finished.append)

        # _save_changes is the body the commit thread runs; calling it here
        # exercises the signal emission without a QThread.
        with patch.object(bad_file, 'save', side_effect=OSError("Permission denied")):
            self.edit_manager._save_changes()

        assert written == [[ok_file.file_id]]
        assert failed == [[f"{bad_file.file_path}: Permission denied"]]
        assert finished == []
        assert self.edit_manager.get_staged_value_for_file(bad_file, 'title') == 'Retained'

    @pytest.mark.skipif(IN_GITHUB_RUNNER, reason="Crashes in github runner with: Fatal Python error: Aborted on qapp")
    def test_commit_changes_runs_save_off_the_gui_thread(self, qapp):
        """The background commit must perform file I/O off the GUI thread.

        Regression: QThread.started was connected straight to an EditManager
        method, so Qt delivered it as a queued call in the GUI thread and the
        'threaded' save silently blocked the UI.
        """
        import threading as threading_mod

        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'Thread Check')

        save_thread_ids = []
        with patch.object(self.dummy_media_file, 'save',
                          side_effect=lambda changes: save_thread_ids.append(threading_mod.get_ident())):
            loop = QEventLoop()
            self.edit_manager.commit_finished.connect(loop.quit)
            self.edit_manager.commit_failed.connect(lambda errors: pytest.fail(f"Commit failed: {errors}"))
            assert self.edit_manager.commit_changes() is True
            loop.exec()

        assert self.edit_manager.wait_for_pending_commit()
        qapp.processEvents()

        assert len(save_thread_ids) == 1
        assert save_thread_ids[0] != threading_mod.get_ident()

    def test_unstage_change_removes_single_tag(self):
        """unstage_change removes one staged tag, leaving others intact."""
        emitted_data = []
        self.edit_manager.staged_changes_exist.connect(emitted_data.append)

        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'New Title')
        self.edit_manager.stage_change([self.dummy_media_file], 'artist', 'New Artist')

        self.edit_manager.unstage_change([self.dummy_media_file], 'title')
        assert self.edit_manager.get_staged_value_for_file(self.dummy_media_file, 'title') is None
        assert self.edit_manager.get_staged_value_for_file(self.dummy_media_file, 'artist') == 'New Artist'
        assert self.edit_manager.has_staged_changes() is True

        self.edit_manager.unstage_change([self.dummy_media_file], 'artist')
        assert self.edit_manager.has_staged_changes() is False
        assert emitted_data[-1] is False

    def test_get_staged_file_ids(self, temp_media_file_factory):
        """get_staged_file_ids reports files with pending edits only."""
        assert self.edit_manager.get_staged_file_ids() == []

        other_file = temp_media_file_factory('sample_dtmf_ansi.mp3')
        self.edit_manager.register_media_files([other_file])
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'A')
        self.edit_manager.stage_change([other_file], 'artist', 'B')

        assert sorted(self.edit_manager.get_staged_file_ids()) == sorted(
            [self.dummy_media_file.file_id, other_file.file_id])

        self.edit_manager.unstage_change([other_file], 'artist')
        assert self.edit_manager.get_staged_file_ids() == [self.dummy_media_file.file_id]

    def test_reset_changes_no_changes_staged(self):
        """Test reset_changes when no changes are staged."""
        emitted_data = []
        self.edit_manager.staged_changes_exist.connect(emitted_data.append)

        # Reset without any staged changes
        self.edit_manager.reset_changes()

        # Verify state remains unchanged
        assert self.edit_manager._staged_changes == {}
        assert self.edit_manager.has_staged_changes() is False

        # Verify signal was emitted (reset_changes always emits signal)
        assert len(emitted_data) == 1
        assert emitted_data[0] is False

    def test_has_staged_changes_empty_dict(self):
        """Test has_staged_changes returns False for empty staged changes."""
        assert self.edit_manager.has_staged_changes() is False

    def test_has_staged_changes_with_changes(self):
        """Test has_staged_changes returns True when changes are staged."""
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'New Title')
        assert self.edit_manager.has_staged_changes() is True

    def test_has_staged_changes_empty_file_dict(self):
        """Test has_staged_changes with file entry but no tags."""
        # Manually create empty dict for a file (edge case)
        self.edit_manager._staged_changes[self.dummy_media_file.file_id] = {KEY_TAG_GENERIC: {}, KEY_TAG_INTERNAL: {}}
        assert self.edit_manager.has_staged_changes() is False

    def test_has_staged_changes_empty_tags_dicts(self):
        """Test has_staged_changes with empty tag dictionaries."""
        # Manually create file entry with empty tag dicts
        self.edit_manager._staged_changes[self.dummy_media_file.file_id] = {KEY_TAG_GENERIC: {}, KEY_TAG_INTERNAL: {}}
        assert self.edit_manager.has_staged_changes() is False

    def test_signal_emissions_independence(self):
        """Test that different signals are emitted independently."""
        self.edit_manager._autosave = False
        autosave_emitted_data = []
        self.edit_manager.autosave_changed.connect(autosave_emitted_data.append)
        changes_emitted_data = []
        self.edit_manager.staged_changes_exist.connect(changes_emitted_data.append)

        # Change autosave - should only emit autosave_changed
        self.edit_manager.set_autosave(True)
        assert len(autosave_emitted_data) == 1
        assert len(changes_emitted_data) == 0

        # Stage changes - should only emit staged_changes_exist
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'New Title')
        assert len(autosave_emitted_data) == 1
        assert len(changes_emitted_data) == 1

        # Change autosave again - should only emit autosave_changed
        self.edit_manager.set_autosave(False)
        assert len(autosave_emitted_data) == 2
        assert len(changes_emitted_data) == 1

    def test_multiple_instances_share_state(self):
        """Test that multiple EditManager instances share the same state."""
        # Create second instance
        edit_manager2 = EditManager()

        # Verify they are the same object
        assert self.edit_manager is edit_manager2

        # Make changes through first instance
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'New Title')
        self.edit_manager.autosave = True

        # Verify changes are reflected in second instance
        assert edit_manager2.has_staged_changes() is True
        assert edit_manager2.autosave is True
        assert edit_manager2._staged_changes[self.dummy_media_file.file_id][KEY_TAG_GENERIC]['title'] == 'New Title'

    def test_stage_change_with_various_value_types(self, temp_media_file_factory):
        """Test staging changes with various value types."""
        test_values = [
            'string_value',
            42,
            3.14,
            ['list', 'of', 'values'],
            {'key': KEY_VALUE},
            None,
            True,
            False
        ]

        for i, value in enumerate(test_values):
            media_file = temp_media_file_factory('sample_dtmf_unicode.mp3')
            self.edit_manager.register_media_files([media_file])
            tag = 'comment'
            self.edit_manager.stage_change([media_file], tag, value)

            assert self.edit_manager._staged_changes[media_file.file_id][KEY_TAG_GENERIC][tag] == value

    def test_stage_change_with_special_characters(self, temp_media_file_factory):
        """Test staging changes with special characters in values."""
        special_values = [
            'Title with ümlauts',
            '艺术家',  # Chinese characters
            '🎵 Musical Notes 🎵',
            'Title\nWith\nNewlines',
            'Title\tWith\tTabs',
            'Title with "quotes"',
            "Title with 'quotes'",
            'Title with /\\*?<>|',
        ]

        for i, value in enumerate(special_values):
            media_file = temp_media_file_factory('sample_dtmf_unicode.mp3')
            self.edit_manager.register_media_files([media_file])
            self.edit_manager.stage_change([media_file], 'title', value)

            assert self.edit_manager._staged_changes[media_file.file_id][KEY_TAG_GENERIC]['title'] == value

    def test_stage_change_preserves_other_files_changes(self, temp_media_file_factory):
        """Test that staging changes for one file doesn't affect other files."""
        media_file1 = temp_media_file_factory('sample_dtmf_ansi.mp3')
        media_file2 = temp_media_file_factory('sample_dtmf_nometa.flac')
        self.edit_manager.register_media_files([media_file1, media_file2])

        # Stage changes for file1
        self.edit_manager.stage_change([media_file1], 'title', 'Title 1')
        self.edit_manager.stage_change([media_file1], 'artist', 'Artist 1')

        # Stage changes for file2
        self.edit_manager.stage_change([media_file2], 'title', 'Title 2')

        # Verify file1 changes are preserved
        assert self.edit_manager._staged_changes[media_file1.file_id][KEY_TAG_GENERIC]['title'] == 'Title 1'
        assert self.edit_manager._staged_changes[media_file1.file_id][KEY_TAG_GENERIC]['artist'] == 'Artist 1'

        # Verify file2 changes are correct
        assert self.edit_manager._staged_changes[media_file2.file_id][KEY_TAG_GENERIC]['title'] == 'Title 2'
        assert 'artist' not in self.edit_manager._staged_changes[media_file2.file_id][KEY_TAG_GENERIC]

    @pytest.mark.parametrize("tag,value", [
        ('title', 'Test Title'),
        ('artist', 'Test Artist'),
        ('album', 'Test Album'),
        ('bpm', '128'),
        ('initialkey', 'C#'),
        ('genre', 'Electronic'),
    ])
    def test_stage_change_common_metadata_tags(self, tag, value, temp_media_file_factory):
        """Test staging changes for common metadata tags."""
        media_file = temp_media_file_factory('sample_dtmf_unicode.mp3')
        self.edit_manager.register_media_files([media_file])
        self.edit_manager.stage_change([media_file], tag, value)

        assert self.edit_manager._staged_changes[media_file.file_id][KEY_TAG_GENERIC][tag] == value

    def test_stage_change_internal_tag_without_provider_raises_error(self):
        """Test that staging an internal tag without provider raises ValueError."""
        with pytest.raises(ValueError, match="Provider must be specified for internal tag"):
            self.edit_manager.stage_change([self.dummy_media_file], INTERNAL_TAG, 'Title', is_internal_tag=True)

    def test_stage_change_internal_tag_with_provider(self):
        """Test staging changes for internal tags with provider context."""
        # Create a mock provider
        mock_provider = Mock()

        self.edit_manager.stage_change([self.dummy_media_file], INTERNAL_TAG, 'New Title', is_internal_tag=True,
                                       provider=mock_provider)

        # Verify the change was staged correctly
        assert self.dummy_media_file.file_id in self.edit_manager._staged_changes
        assert self.edit_manager._staged_changes[self.dummy_media_file.file_id][KEY_TAG_GENERIC] == {}
        assert self.edit_manager._staged_changes[self.dummy_media_file.file_id][KEY_TAG_INTERNAL][INTERNAL_TAG][
                   KEY_VALUE] == 'New Title'
        assert self.edit_manager._staged_changes[self.dummy_media_file.file_id][KEY_TAG_INTERNAL][INTERNAL_TAG][
                   KEY_PROVIDER] is mock_provider

    def test_get_staged_value_for_generic_tag(self):
        """Test getting staged value for generic tags."""
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'Test Title')

        assert self.edit_manager.get_staged_value_for_file(self.dummy_media_file, 'title') == 'Test Title'
        assert self.edit_manager.get_staged_value_for_file(self.dummy_media_file, 'title',
                                                           is_internal_tag=False) == 'Test Title'
        assert self.edit_manager.get_staged_value_for_file(self.dummy_media_file, 'title', is_internal_tag=True) is None

    def test_get_staged_value_for_internal_tag(self):
        """Test getting staged value for internal tags."""
        mock_provider = Mock()
        self.edit_manager.stage_change([self.dummy_media_file], INTERNAL_TAG, 'Test Title', is_internal_tag=True,
                                       provider=mock_provider)

        assert self.edit_manager.get_staged_value_for_file(self.dummy_media_file, INTERNAL_TAG,
                                                           is_internal_tag=True) == 'Test Title'
        assert self.edit_manager.get_staged_value_for_file(self.dummy_media_file, INTERNAL_TAG, is_internal_tag=False) is None

    def test_get_staged_value_nonexistent_file(self):
        """Test getting staged value for nonexistent file returns None."""
        assert self.edit_manager.get_staged_value_for_file(DummyMediaFile('nonexistent.mp3'), 'title') is None

    def test_get_staged_changes_for_file(self):
        """Test getting all staged changes for a specific file."""
        # Stage some changes
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'Test Title')
        mock_provider = Mock()
        self.edit_manager.stage_change([self.dummy_media_file], INTERNAL_TAG, 'Internal Title', is_internal_tag=True,
                                       provider=mock_provider)

        changes = self.edit_manager.get_staged_changes_for_file(self.dummy_media_file)
        expected = {
            KEY_TAG_GENERIC: {'title': 'Test Title'},
            KEY_TAG_INTERNAL: {INTERNAL_TAG: {KEY_VALUE: 'Internal Title', KEY_PROVIDER: mock_provider}}
        }
        assert changes == expected

    @pytest.mark.skipif(IN_GITHUB_RUNNER, reason="Crashes in github runner with: Fatal Python error: Aborted, test_edit_manager.py, line 16 in qapp")
    def test_commit_changes_emits_signal_with_provider_context(self):
        """Test that commit_changes emits signal with provider context."""
        # Stage some changes
        self.edit_manager.stage_change([self.dummy_media_file], 'title', 'Test Title')
        mock_provider = Mock()
        self.edit_manager.stage_change([self.dummy_media_file], INTERNAL_TAG, 'Internal Title', is_internal_tag=True,
                                       provider=mock_provider)

        log.debug(f"dummy_media_file.file_id: {self.dummy_media_file.file_id}")
        log.debug(f"_staged_changes: {self.edit_manager._staged_changes}")
        log.debug(f"_media_files: {self.edit_manager._media_files}")

        # Create a list to capture emitted data
        emitted_data = []
        self.edit_manager.commit_finished.connect(emitted_data.append)

        # Commit changes
        loop = QEventLoop()
        self.edit_manager.commit_finished.connect(loop.quit)
        self.edit_manager.commit_failed.connect(lambda errors: pytest.fail(f"Commit failed with errors: {errors}"))
        self.edit_manager.commit_changes()
        loop.exec()
        assert self.edit_manager.wait_for_pending_commit()

        # Verify signal was emitted with correct data
        assert len(emitted_data) == 1
        saved_file_ids = emitted_data[0]

        assert self.dummy_media_file.file_id in saved_file_ids


def test_stage_change_refuses_tags_the_file_cannot_store(temp_media_file_factory):
    """The staging guard: an unwritable tag is refused before anything is
    staged, for every file in the call."""
    from util.exceptions import UnwritableTagsError
    EditManager._instance = None
    edit_manager = EditManager()
    try:
        mp3 = temp_media_file_factory('sample_dtmf_unicode.mp3')
        wav = temp_media_file_factory('lyjia_house_claves_delay_120bpm.wav')
        edit_manager.register_media_files([mp3, wav])

        with pytest.raises(UnwritableTagsError):
            edit_manager.stage_change([mp3], KEY_REMIXER, 'Someone')
        with pytest.raises(UnwritableTagsError):
            edit_manager.stage_change([mp3, wav], 'title', 'Both')

        assert not edit_manager.has_staged_changes()
    finally:
        EditManager._instance = None
