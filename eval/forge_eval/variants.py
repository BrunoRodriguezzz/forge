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
    shutil.copy2(harness_dir / "hooks" / "review-gate.sh", claude_dir / "hooks" / "review-gate.sh")
    shutil.copyfile(harness_dir / "settings.hooks.json", claude_dir / "settings.json")


def credentials_changed(home: Path, original: Path | None) -> bool:
    """True if the CLI rewrote its copy of the credentials during the run, e.g. after refreshing an OAuth token."""
    copy = home / ".claude" / ".credentials.json"
    return original is not None and copy.is_file() and copy.read_bytes() != original.read_bytes()


def remove_credentials(home: Path) -> None:
    (home / ".claude" / ".credentials.json").unlink(missing_ok=True)
