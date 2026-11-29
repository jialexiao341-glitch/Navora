"""Merge the two electron-builder macOS manifests before publishing."""

import argparse
from pathlib import Path

import yaml


def merge_manifests(paths, dist, version):
    manifests = [yaml.safe_load(path.read_text(encoding="utf-8")) for path in paths]
    files = []
    seen = set()
    for manifest in manifests:
        if not isinstance(manifest, dict) or manifest.get("version") != version:
            raise ValueError(f"Expected macOS update metadata for {version}")
        entries = manifest.get("files")
        if not isinstance(entries, list) or not entries:
            raise ValueError("macOS update metadata has no files")
        for entry in entries:
            name = entry["url"]
            if Path(name).name != name or name in seen or not (dist / name).is_file():
                raise ValueError(f"Missing or duplicate macOS asset: {name}")
            seen.add(name)
            files.append(entry)
    for arch in ("arm64", "x64"):
        if not any(name.endswith(f"-{arch}.zip") for name in seen):
            raise ValueError(f"Missing macOS updater ZIP for {arch}")
    return {**manifests[0], "files": files}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("dist", type=Path)
    parser.add_argument("manifests", type=Path, nargs=2)
    args = parser.parse_args()
    merged = merge_manifests(args.manifests, args.dist, args.version)
    (args.dist / "latest-mac.yml").write_text(
        yaml.safe_dump(merged, sort_keys=False), encoding="utf-8",
    )
