# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage the notices from installed Python distribution metadata."""

from importlib import metadata
from pathlib import Path
from shutil import copyfile
import sys


def main() -> None:
    dest = Path(sys.argv[1])
    dest.mkdir(parents=True, exist_ok=True)
    packages = []
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        packages.append(f"{name}=={dist.version}")
        for listed in dist.files or ():
            if not any(p.endswith(".dist-info") for p in listed.parts):
                continue
            if not ("licenses" in listed.parts or listed.name.upper().startswith(("LICENSE", "COPYING", "NOTICE"))):
                continue
            source = dist.locate_file(listed)
            if source.is_file():
                target = dest / "licenses" / name / listed.name
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(source, target)
    (dest / "python-packages.txt").write_text("\n".join(sorted(packages, key=str.lower)) + "\n", "utf-8")


if __name__ == "__main__":
    main()
