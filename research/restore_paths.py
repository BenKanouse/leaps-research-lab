"""Restore the generated trade-path data required by the static dashboard."""
from pathlib import Path, PurePosixPath
import shutil
import tarfile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "data" / "historical-paths.tar.gz"
DIST = ROOT / "dist"


def main():
    with tarfile.open(ARCHIVE, "r:gz") as archive:
        members = [member for member in archive.getmembers() if member.isfile()]
        names = set()
        for member in members:
            parts = PurePosixPath(member.name).parts
            if (len(parts) != 3 or parts[0] != "paths"
                    or parts[1] not in {"SPY", "QQQ"}
                    or not parts[2].endswith(".json.gz") or parts[2] in {".", ".."}):
                raise ValueError(f"Unexpected dataset member: {member.name}")
            if member.name in names:
                raise ValueError(f"Duplicate dataset member: {member.name}")
            names.add(member.name)
        for symbol in ("SPY", "QQQ"):
            if sum(name.startswith(f"paths/{symbol}/") for name in names) != 750:
                raise ValueError(f"Expected 750 {symbol} path files")
        for member in members:
            destination = DIST.joinpath(*PurePosixPath(member.name).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, destination.open("wb") as target:
                shutil.copyfileobj(source, target)
    print(f"Restored {len(members)} historical path files to {DIST / 'paths'}")


if __name__ == "__main__":
    main()
