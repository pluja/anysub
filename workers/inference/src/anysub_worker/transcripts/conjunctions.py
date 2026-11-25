import json
from pathlib import Path

_DATA = json.loads((Path(__file__).with_name("conjunctions.json")).read_text(encoding="utf-8"))
CONJUNCTIONS: dict[str, frozenset[str]] = {
    language: frozenset(words) for language, words in _DATA["conjunctions"].items()
}
COMMAS: dict[str, str] = _DATA["commas"]
