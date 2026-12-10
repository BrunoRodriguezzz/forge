import shutil
from enum import StrEnum
from pathlib import Path


class Variant(StrEnum):
    BASELINE = "baseline"
    HARNESS = "harness"


def build_home(variant: Variant, home: Path, harness_dir: Path, credentials: Path | None) -> None:
    """Create an isolated HOME whose ~/.claude holds only what the variant needs."""
    claude_dir = home / ".claude"
    claude_dir.mkdir(parents=True)
    if credentials is not None:
        target = claude_dir / ".credentials.json"
        shutil.copyfile(credentials, target)
        target.chmod(0o600)
    if variant is Variant.BASELINE:
        return
    shutil.copyfile(harness_dir / "CLAUDE.md", claude_dir / "CLAUDE.md")
    shutil.copytree(harness_dir / "agents", claude_dir / "agents")
    (claude_dir / "hooks").mkdir()
    for hook in ("review-gate.sh", "quality-gate.py"):
        shutil.copy2(harness_dir / "hooks" / hook, claude_dir / "hooks" / hook)
    shutil.copytree(harness_dir / "rules", claude_dir / "rules")
    shutil.copytree(harness_dir / "skills", claude_dir / "skills")
    shutil.copyfile(harness_dir / "settings.hooks.json", claude_dir / "settings.json")


def read_credentials(home: Path) -> bytes | None:
    path = home / ".claude" / ".credentials.json"
    return path.read_bytes() if path.is_file() else None


def credentials_changed(home: Path, copied: bytes | None) -> bool:
    """True if the CLI rewrote its copy of the credentials during the run, e.g. after refreshing an OAuth token."""
    current = read_credentials(home)
    return copied is not None and current is not None and current != copied


def remove_credentials(home: Path) -> None:
    (home / ".claude" / ".credentials.json").unlink(missing_ok=True)
