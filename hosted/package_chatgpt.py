"""Build a ChatGPT Directory review ZIP from the checked-in release metadata."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


HOSTED = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New ZIP path")
    parser.add_argument("--demo-url", help="Reviewer-accessible HTTPS video URL, after recording")
    args = parser.parse_args()

    source = HOSTED / "chatgpt"
    release = json.loads((HOSTED.parent / "server.json").read_bytes())
    manifest_path = ".codex-plugin/plugin.json"
    mcp_path = ".mcp.json"
    manifest = json.loads((source / manifest_path).read_bytes())
    mcp = json.loads((source / mcp_path).read_bytes())
    remote = mcp["mcpServers"]["verint-icd"]
    if manifest["version"] != release["version"] or remote["url"] != release["remotes"][0]["url"]:
        parser.error("The plugin version or endpoint differs from server.json.")
    if args.demo_url:
        url = urlsplit(args.demo_url)
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            parser.error("The video must have an HTTPS URL without embedded credentials.")
        manifest["extensions"]["com.openai"]["review"]["demo_recording_url"] = args.demo_url

    entries = {
        "LICENSE": (HOSTED.parent / "LICENSE").read_bytes(),
        manifest_path: (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        mcp_path: (source / mcp_path).read_bytes(),
        "assets/icon.png": (source / "assets/icon.png").read_bytes(),
        "skills/verint-icd-hosted/SKILL.md": (source / "skills/verint-icd-hosted/SKILL.md").read_bytes(),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.output, "x") as archive:
        for name, data in sorted(entries.items()):
            item = ZipInfo(name)
            item.external_attr = 0o644 << 16
            archive.writestr(item, data, compress_type=ZIP_DEFLATED)
    digest = hashlib.sha256(args.output.read_bytes()).hexdigest()
    print(f"{digest}  {args.output}")


if __name__ == "__main__":
    main()
