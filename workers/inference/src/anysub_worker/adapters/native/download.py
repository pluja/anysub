"""Downloads one file of a Hugging Face repository into the cache. Runs as a child
process so that a cancelled download stops at once instead of finishing in an
abandoned thread."""

from __future__ import annotations

import sys
from importlib import import_module


def main() -> int:
    repository, revision, path, cache_directory = sys.argv[1:5]
    try:
        hf_hub_download = import_module("huggingface_hub").hf_hub_download
        hf_hub_download(repository, path, revision=revision, cache_dir=cache_directory)
    except Exception as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
