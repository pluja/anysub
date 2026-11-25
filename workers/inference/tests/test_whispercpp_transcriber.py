from pathlib import Path

import pytest

from anysub_worker.adapter import AdapterExecutionError
from anysub_worker.adapters.whispercpp.transcriber import parse_whisper_output


def test_raw_control_characters_and_broken_bytes_still_parse(tmp_path: Path) -> None:
    output = tmp_path / "whisper.json"
    output.write_bytes(
        b'{"result": {"language": "ja"}, "transcription": ['
        b'{"offsets": {"from": 0, "to": 1500}, "text": " line one\tand\ntwo"},'
        b'{"offsets": {"from": 1500, "to": 2000}, "text": " \xe3\x81"},'
        b'{"offsets": {"from": 2000, "to": 2100}, "text": "  "}]}'
    )

    result = parse_whisper_output(output, None)

    assert result.language == "ja"
    assert [segment["text"] for segment in result.segments] == ["line one and two", "�"]
    assert (result.segments[0]["start"], result.segments[0]["end"]) == (0.0, 1.5)


def test_a_segment_without_times_is_an_adapter_error(tmp_path: Path) -> None:
    output = tmp_path / "whisper.json"
    output.write_text('{"transcription": [{"text": "hello"}]}')

    with pytest.raises(AdapterExecutionError, match="without a readable transcript"):
        parse_whisper_output(output, "en")
