import os
import json
import shutil
import sys
from unittest.mock import patch, MagicMock
import pytest
from mutagen.easyid3 import EasyID3
from yaamt import main, analysis_status, SYS_RETURN_ERROR, SYS_RETURN_FILE_NOT_FOUND, SYS_RETURN_FILE_INVALID, SYS_RETURN_SUCCESS
from providers.analysis.base import AnalyzerResult
from util.const import ANALYSIS_STATUS_SUCCESS, ANALYSIS_STATUS_SKIPPED, ANALYSIS_STATUS_ERROR

# Fixture file to use for testing
SOURCE_FILE = os.path.join(os.path.dirname(__file__), "fixtures/metadata/sample_dtmf_unicode.mp3")
SOURCE_FILE_NO_META = os.path.join(os.path.dirname(__file__), "fixtures/metadata/sample_dtmf_nometa.mp3")


@pytest.fixture
def mock_argv():
    """Fixture to mock sys.argv."""
    with patch.object(sys, 'argv', ['src/yaamt.py']):
        yield sys.argv


class TestMainCli:
    def test_no_args_prints_help(self, mock_argv, capsys):
        """Verify that running with no arguments prints the help message."""
        exit_code = main()
        assert exit_code == SYS_RETURN_SUCCESS
        captured = capsys.readouterr()
        assert "YAAMT - Yet Another Audio Metadata Tool" in captured.out

    def test_read_metadata_text(self, tmp_path, mock_argv, capsys):
        """Verify reading metadata in plain text format."""
        test_file = tmp_path / "test.mp3"
        shutil.copy(SOURCE_FILE, test_file)
        mock_argv.extend(['read', '-f', 'list', str(test_file)])

        exit_code = main()
        assert exit_code == SYS_RETURN_SUCCESS
        captured = capsys.readouterr()
        assert "Metadata for:" in captured.out
        assert "artist" in captured.out
        assert "Lyjia" in captured.out
        assert "album" in captured.out
        assert "pytest" in captured.out

    def test_read_metadata_json(self, tmp_path, mock_argv, capsys):
        """Verify reading metadata in JSON format."""
        test_file = tmp_path / "test.mp3"
        shutil.copy(SOURCE_FILE, test_file)
        mock_argv.extend(['read', '-f', 'json', str(test_file)])

        exit_code = main()
        assert exit_code == SYS_RETURN_SUCCESS
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["tags"]["artist"]["value"] == "Lyjia"
        assert data[0]["tags"]["album"]["value"] == "pytest"

    def test_file_not_found(self, mock_argv, capsys):
        """Test handling of file not found errors."""
        mock_argv.extend(['read', "non_existent_file.mp3"])
        exit_code = main()
        assert exit_code == SYS_RETURN_FILE_NOT_FOUND
        captured = capsys.readouterr()
        assert "No supported audio files found" in captured.err

    def test_update_single_tag(self, tmp_path, mock_argv, capsys):
        """Test updating a single tag."""
        test_file = tmp_path / "test.mp3"
        shutil.copy(SOURCE_FILE, test_file)
        mock_argv.extend(['write', '--tag', 'artist=New Artist', str(test_file)])

        exit_code = main()
        assert exit_code == SYS_RETURN_SUCCESS

        audio = EasyID3(str(test_file))
        assert audio['artist'] == ['New Artist']

        captured = capsys.readouterr()
        assert "Successfully updated" in captured.out

    def test_update_multiple_tags(self, tmp_path, mock_argv):
        """Test updating multiple tags at once."""
        test_file = tmp_path / "test.mp3"
        shutil.copy(SOURCE_FILE, test_file)
        mock_argv.extend([
            'write',
            '--tag', 'artist=New Artist',
            '--tag', 'album=New Album',
            str(test_file)
        ])

        exit_code = main()
        assert exit_code == SYS_RETURN_SUCCESS

        audio = EasyID3(str(test_file))
        assert audio['artist'] == ['New Artist']
        assert audio['album'] == ['New Album']

    def test_update_tags_shortcut(self, tmp_path, mock_argv):
        """Test updating tags using shortcut arguments."""
        test_file = tmp_path / "test.mp3"
        shutil.copy(SOURCE_FILE, test_file)
        mock_argv.extend([
            'write',
            '--artist', 'Shortcut Artist',
            '--album', 'Shortcut Album',
            str(test_file)
        ])

        exit_code = main()
        assert exit_code == SYS_RETURN_SUCCESS

        audio = EasyID3(str(test_file))
        assert audio['artist'] == ['Shortcut Artist']
        assert audio['album'] == ['Shortcut Album']

    def test_update_internal_tag(self, tmp_path, mock_argv, capsys):
        """Test updating an internal tag (using encodedby as a regular tag)."""
        test_file = tmp_path / "test.mp3"
        shutil.copy(SOURCE_FILE_NO_META, test_file)
        # Note: In the new CLI, we write internal tags as regular tags
        # The old --update-internal-tag is no longer supported
        mock_argv.extend(['write', '--tag', 'encodedby=TestEncoder', str(test_file)])

        exit_code = main()
        assert exit_code == SYS_RETURN_SUCCESS

        audio = EasyID3(str(test_file))
        assert audio['encodedby'] == ['TestEncoder']

    def test_analysis_status_reports_skipped_before_success(self):
        """Skipped results carry success=True and must not count as successes."""
        assert analysis_status(AnalyzerResult(success=True, skipped=True, error='x')) == ANALYSIS_STATUS_SKIPPED
        assert analysis_status(AnalyzerResult(success=True, data={})) == ANALYSIS_STATUS_SUCCESS
        assert analysis_status(AnalyzerResult(success=False, error='x')) == ANALYSIS_STATUS_ERROR

    def test_analyze_write_on_unwritable_format_reports_skipped(self, tmp_path, mock_argv, capsys):
        """`analyze -w` on a file that cannot store the result reports the file
        as skipped in the results and exits with an error, not success."""
        wav_source = os.path.join(os.path.dirname(__file__), "fixtures/metadata/lyjia_house_claves_delay_120bpm.wav")
        test_file = tmp_path / "test.wav"
        shutil.copy(wav_source, test_file)
        report = tmp_path / "report.json"
        mock_argv.extend(['analyze', 'LibrosaChromagramKeyAnalyzer', '-w', '-f', 'json',
                          '-o', str(report), str(test_file)])

        exit_code = main()

        assert exit_code == SYS_RETURN_ERROR
        captured = capsys.readouterr()
        rows = json.loads(report.read_text(encoding='utf-8'))
        assert rows[0]['status'] == ANALYSIS_STATUS_SKIPPED
        assert 'initialkey' in rows[0]['error']
        assert 'Successfully analyzed' not in captured.out

    @pytest.mark.parametrize('with_good_file', [True, False])
    def test_analyze_write_reports_failed_save_as_error(self, tmp_path, mock_argv, capsys, with_good_file):
        """Issue #100: `analyze -w` reports a file whose tags could not be
        written as an error row, and exits with an error when no file was
        written."""
        from models.media_file import MediaFile
        from providers.analysis.base import AnalyzerBase
        from util.const import KEY_COMMENT
        from workers.analyzer_dispatcher import SAVE_FAILED_PREFIX

        class StubAnalyzer(AnalyzerBase):
            name = "Stub Analyzer"
            description = "test"
            category = "loudness"
            version = "1.0.0"

            def analyze(self) -> AnalyzerResult:
                return AnalyzerResult(success=True, data={KEY_COMMENT: "analyzed"})

        bad_file = tmp_path / "bad.mp3"
        good_file = tmp_path / "good.mp3"
        shutil.copy(SOURCE_FILE, bad_file)
        shutil.copy(SOURCE_FILE, good_file)
        paths = [str(good_file), str(bad_file)] if with_good_file else [str(bad_file)]

        real_save = MediaFile.save

        def save_refusing_bad_file(media_file, changes):
            if media_file.file_path == str(bad_file):
                raise PermissionError("Permission denied")
            return real_save(media_file, changes)

        report = tmp_path / "report.json"
        mock_argv.extend(['analyze', 'StubAnalyzer', '-w', '-f', 'json', '-o', str(report), *paths])
        with patch('yaamt.get_analyzer_by_name', return_value=StubAnalyzer), \
                patch.object(MediaFile, 'save', save_refusing_bad_file):
            exit_code = main()

        rows = {row['filepath']: row for row in json.loads(report.read_text(encoding='utf-8'))}
        assert rows[str(bad_file)]['status'] == ANALYSIS_STATUS_ERROR
        assert rows[str(bad_file)]['error'] == SAVE_FAILED_PREFIX + "Permission denied"
        if with_good_file:
            assert rows[str(good_file)]['status'] == ANALYSIS_STATUS_SUCCESS
            assert exit_code == SYS_RETURN_SUCCESS
        else:
            assert exit_code == SYS_RETURN_ERROR
            assert 'Successfully analyzed' not in capsys.readouterr().out

    def test_write_refuses_tags_the_format_cannot_store(self, tmp_path, mock_argv, capsys):
        """Unwritable tags are refused up front with the file and tag named;
        the storable tags in the same command are still written."""
        test_file = tmp_path / "test.mp3"
        shutil.copy(SOURCE_FILE, test_file)
        mock_argv.extend(['write', '--tag', 'artist=Kept', '--tag', 'remixer=Refused', str(test_file)])

        exit_code = main()

        assert exit_code == SYS_RETURN_ERROR
        assert EasyID3(str(test_file))['artist'] == ['Kept']
        captured = capsys.readouterr()
        assert str(test_file) in captured.err and 'remixer' in captured.err

    def test_write_mixed_formats_writes_only_files_that_can_store_the_tag(self, tmp_path, mock_argv, capsys):
        wav_source = os.path.join(os.path.dirname(__file__), "fixtures/metadata/lyjia_house_claves_delay_120bpm.wav")
        mp3_file = tmp_path / "test.mp3"
        wav_file = tmp_path / "test.wav"
        shutil.copy(SOURCE_FILE, mp3_file)
        shutil.copy(wav_source, wav_file)
        wav_bytes = wav_file.read_bytes()
        mock_argv.extend(['write', '--artist', 'Mixed', str(tmp_path)])

        exit_code = main()

        assert exit_code == SYS_RETURN_ERROR
        assert EasyID3(str(mp3_file))['artist'] == ['Mixed']
        assert wav_file.read_bytes() == wav_bytes
        captured = capsys.readouterr()
        assert str(wav_file) in captured.err
        # Refused before staging, so the MP3's write is a clean success.
        assert "Successfully updated 1 file(s)" in captured.out

    def test_corrupted_file(self, tmp_path, mock_argv, capsys):
        """Test handling of a corrupted file."""
        corrupted_file = tmp_path / "corrupted.mp3"
        with open(corrupted_file, "w") as f:
            f.write("this is not an mp3 file")
        mock_argv.extend(['read', str(corrupted_file)])

        exit_code = main()
        assert exit_code == SYS_RETURN_FILE_INVALID
        captured = capsys.readouterr()
        assert "Failed to load" in captured.err

    def test_directory_processing(self, tmp_path, mock_argv, capsys):
        """Test processing a directory of files."""
        test_dir = tmp_path / "music"
        os.makedirs(test_dir)
        shutil.copy(SOURCE_FILE, test_dir / "test1.mp3")
        shutil.copy(SOURCE_FILE_NO_META, test_dir / "test2.mp3")
        mock_argv.extend(['read', '-f', 'json', str(test_dir)])

        exit_code = main()
        assert exit_code == SYS_RETURN_SUCCESS
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert len(data) == 2

    def test_directory_recursive(self, tmp_path, mock_argv, capsys):
        """Test recursive directory scanning."""
        test_dir = tmp_path / "music"
        sub_dir = test_dir / "subdir"
        os.makedirs(sub_dir)
        shutil.copy(SOURCE_FILE, test_dir / "test1.mp3")
        shutil.copy(SOURCE_FILE_NO_META, sub_dir / "test2.mp3")
        mock_argv.extend(['read', '-R', '-f', 'json', str(test_dir)])

        exit_code = main()
        assert exit_code == SYS_RETURN_SUCCESS
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert len(data) == 2

    def test_update_tags_directory(self, tmp_path, mock_argv):
        """Test updating tags for all files in a directory."""
        test_dir = tmp_path / "music"
        os.makedirs(test_dir)
        shutil.copy(SOURCE_FILE, test_dir / "test1.mp3")
        shutil.copy(SOURCE_FILE_NO_META, test_dir / "test2.mp3")
        mock_argv.extend(['write', '--artist', 'Same Artist', str(test_dir)])

        exit_code = main()
        assert exit_code == SYS_RETURN_SUCCESS

        audio1 = EasyID3(test_dir / "test1.mp3")
        assert audio1['artist'] == ['Same Artist']
        audio2 = EasyID3(test_dir / "test2.mp3")
        assert audio2['artist'] == ['Same Artist']
