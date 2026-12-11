"""Package only the prepared train/dev examples and training script for Colab."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
VERSIONS = {
    # v1: public English data only (pilot-001). v2: synthetic EN/FR star schemas + public mix.
    "v1": ("ask-the-warehouse-colab-input.zip", "processed"),
    "v2": ("ask-the-warehouse-colab-input-v2.zip", "processed-v2"),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=VERSIONS, default="v1")
    version = parser.parse_args().version
    zip_name, data_dir = VERSIONS[version]
    OUTPUT = ROOT / "training" / zip_name
    FILES = (
        ROOT / "training" / "colab_train.py",
        ROOT / "training" / data_dir / "train.jsonl",
        ROOT / "training" / data_dir / "dev.jsonl",
    )
    missing = [str(path) for path in FILES if not path.is_file()]
    if missing:
        raise FileNotFoundError("Build the SFT data first; missing: " + ", ".join(missing))
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(OUTPUT, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for path in FILES:
            info = ZipInfo(path.relative_to(ROOT).as_posix(), date_time=(2024, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED,
                             compresslevel=6)
    digest = hashlib.sha256(OUTPUT.read_bytes()).hexdigest()
    print(f"Created {OUTPUT} ({OUTPUT.stat().st_size:,} bytes)")
    print(f"SHA-256 {digest}")
    print("Contains only the training script and train/dev examples; the held-out test set is excluded.")


if __name__ == "__main__":
    main()
