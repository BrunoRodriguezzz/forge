import stat
from pathlib import Path

from forge_eval.variants import Variant, build_home, credentials_changed, read_credentials, remove_credentials

HARNESS_DIR = Path(__file__).resolve().parents[3] / "claude"


def _files(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}


def _credentials(tmp_path: Path) -> Path:
    path = tmp_path / "credentials.json"
    path.write_text('{"token": "x"}', encoding="utf-8")
    return path


def test_baseline_home_holds_only_credentials(tmp_path: Path):
    home = tmp_path / "home"
    build_home(Variant.BASELINE, home, HARNESS_DIR, _credentials(tmp_path))
    assert _files(home) == {".claude/.credentials.json"}


def test_harness_home_holds_exactly_the_harness(tmp_path: Path):
    home = tmp_path / "home"
    build_home(Variant.HARNESS, home, HARNESS_DIR, _credentials(tmp_path))
    assert _files(home) == {
        ".claude/.credentials.json",
        ".claude/CLAUDE.md",
        ".claude/agents/plan-reviewer.md",
        ".claude/agents/code-reviewer.md",
        ".claude/hooks/review-gate.sh",
        ".claude/hooks/quality-gate.py",
        ".claude/rules/semgrep/forge.yml",
        ".claude/skills/forge-review/SKILL.md",
        ".claude/skills/forge-audit/SKILL.md",
        ".claude/skills/forge-debt/SKILL.md",
        ".claude/settings.json",
    }
    assert (home / ".claude/settings.json").read_text() == (HARNESS_DIR / "settings.hooks.json").read_text()
    assert (home / ".claude/CLAUDE.md").read_text() == (HARNESS_DIR / "CLAUDE.md").read_text()
    assert (home / ".claude/hooks/review-gate.sh").stat().st_mode & stat.S_IXUSR
    assert (home / ".claude/hooks/quality-gate.py").stat().st_mode & stat.S_IXUSR


def test_credentials_are_private_and_removable(tmp_path: Path):
    home = tmp_path / "home"
    build_home(Variant.BASELINE, home, HARNESS_DIR, _credentials(tmp_path))
    assert stat.S_IMODE((home / ".claude/.credentials.json").stat().st_mode) == 0o600
    remove_credentials(home)
    assert _files(home) == set()


def test_detects_credentials_rewritten_during_the_run(tmp_path: Path):
    original = _credentials(tmp_path)
    home = tmp_path / "home"
    build_home(Variant.BASELINE, home, HARNESS_DIR, original)
    copied = read_credentials(home)
    original.write_text('{"token": "refreshed by the real session"}')
    assert not credentials_changed(home, copied)
    (home / ".claude/.credentials.json").write_text('{"token": "refreshed"}')
    assert credentials_changed(home, copied)
    assert not credentials_changed(home, None)


def test_building_a_home_leaves_the_harness_sources_untouched(tmp_path: Path):
    before = {path: (HARNESS_DIR / path).read_bytes() for path in _files(HARNESS_DIR)}
    build_home(Variant.HARNESS, tmp_path / "home", HARNESS_DIR, None)
    assert {path: (HARNESS_DIR / path).read_bytes() for path in _files(HARNESS_DIR)} == before
