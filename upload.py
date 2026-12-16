# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "notion-client",
# ]
# ///

import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(
        str(Path(__file__).parent / "src" / "sphinx_notion" / "upload.py"),
        run_name="__main__",
    )
