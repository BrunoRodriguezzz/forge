#!/usr/bin/env python3
"""Runs deterministic checks on the files Claude edits: semgrep rules, the project's linters and its fast tests.

Only findings introduced in this session count. Each file is compared with its content before the
session's first edit of it, so existing debt in the project never blocks the agent. The fast tests are
the command a project declares in .forge.toml ([checks] tests = "..."); they run before finishing a
turn that changed code.

Usage: quality-gate.py <pre-edit|post-edit|stop>  (hook JSON on stdin)
  pre-edit   saves the file's content before its first edit
  post-edit  reports to Claude the findings the edit introduced
  stop       blocks finishing the turn while introduced findings remain
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

MAX_STOP_BLOCKS = 3
TOOL_TIMEOUT_SECONDS = 60
TESTS_TIMEOUT_SECONDS = 300
TEST_OUTPUT_LINES = 40
PROJECT_CONFIG = ".forge.toml"
GLOBAL_SEMGREP_RULES = Path(__file__).resolve().parent.parent / "rules" / "semgrep"
SEMGREP_SUFFIXES = {
    ".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts",
    ".go", ".java", ".kt", ".rb", ".rs", ".php", ".cs", ".scala", ".swift", ".c", ".h", ".cpp", ".hpp",
}
RUFF_SUFFIXES = {".py", ".pyi"}
ESLINT_SUFFIXES = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
ESLINT_CONFIGS = (
    "eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts",
    ".eslintrc", ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json", ".eslintrc.yml", ".eslintrc.yaml",
)


@dataclass(frozen=True)
class Finding:
    tool: str
    rule: str
    path: str
    line: int
    message: str
    code: str

    @property
    def identity(self) -> tuple[str, str, str]:
        """What a finding is, regardless of where it moved: line numbers shift when code is edited above it."""
        return (self.tool, self.rule, self.code)


@dataclass
class Scan:
    findings: list[Finding]
    problems: list[str]


class Session:
    """Per-session state: the content of each edited file before the session first touched it."""

    def __init__(self, session_id: str):
        self.root = Path.home() / ".claude" / "state" / "quality-gate" / session_id
        self.snapshots = self.root / "snapshots"
        self.manifest_path = self.root / "files.json"

    def manifest(self) -> dict[str, str | None]:
        if not self.manifest_path.is_file():
            return {}
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def remember_original(self, path: Path) -> None:
        manifest = self.manifest()
        if str(path) in manifest:
            return
        snapshot = None
        if path.is_file():
            snapshot = hashlib.sha256(str(path).encode()).hexdigest()
            self.snapshots.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, self.snapshots / snapshot)
        manifest[str(path)] = snapshot
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    def original(self, path: Path) -> bytes | None:
        snapshot = self.manifest().get(str(path))
        return None if snapshot is None else (self.snapshots / snapshot).read_bytes()

    def is_tracked(self, path: Path) -> bool:
        return str(path) in self.manifest()

    def tracked_files(self) -> list[Path]:
        return [Path(path) for path in self.manifest()]

    def fingerprint(self, files: list[Path]) -> str:
        digest = hashlib.sha256()
        for path in sorted(files):
            digest.update(str(path).encode())
            digest.update(path.read_bytes() if path.is_file() else b"<absent>")
        return digest.hexdigest()

    def tests_passed_for(self) -> str | None:
        marker = self.root / "tests-passed"
        return marker.read_text() if marker.is_file() else None

    def remember_tests_passed(self, fingerprint: str) -> None:
        (self.root / "tests-passed").write_text(fingerprint)

    def count_stop_block(self) -> int:
        counter = self.root / "stop-blocks"
        blocks = int(counter.read_text()) + 1 if counter.is_file() else 1
        counter.write_text(str(blocks))
        return blocks

    def reset_stop_blocks(self) -> None:
        (self.root / "stop-blocks").unlink(missing_ok=True)

    def first_report_of(self, problems: list[str]) -> list[str]:
        """Problems not reported in this session yet, so a missing tool is reported once."""
        reported_path = self.root / "reported-problems.json"
        reported = set(json.loads(reported_path.read_text())) if reported_path.is_file() else set()
        new = [problem for problem in problems if problem not in reported]
        if new:
            self.root.mkdir(parents=True, exist_ok=True)
            reported_path.write_text(json.dumps(sorted(reported | set(new))))
        return new


def run_tool(command: list[str], cwd: Path, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(command, cwd=cwd, input=stdin, capture_output=True, timeout=TOOL_TIMEOUT_SECONDS)


def line_at(content: bytes, line: int) -> str:
    lines = content.decode("utf-8", errors="replace").splitlines()
    return lines[line - 1].strip() if 0 < line <= len(lines) else ""


def semgrep_configs(project: Path) -> list[Path]:
    candidates = [GLOBAL_SEMGREP_RULES, project / ".semgrep", project / ".semgrep.yml", project / ".semgrep.yaml"]
    return [path for path in candidates if path.exists()]


def semgrep_scan(project: Path, versions: dict[str, bytes]) -> Scan:
    """Scans every version in a temporary copy that keeps its path relative to the project, so path filters in rules still apply."""
    configs = semgrep_configs(project)
    targets = [rel for rel in versions if Path(rel).suffix in SEMGREP_SUFFIXES]
    if not configs or not targets:
        return Scan([], [])
    if shutil.which("semgrep") is None:
        return Scan([], ["semgrep is not installed: the semgrep rules were not checked"])
    with tempfile.TemporaryDirectory(prefix="quality-gate-") as tmp:
        root = Path(tmp)
        for rel in targets:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(versions[rel])
        config_args = [arg for config in configs for arg in ("--config", str(config))]
        result = run_tool(
            ["semgrep", "scan", "--metrics=off", "--disable-version-check", "--quiet", "--json", *config_args, *targets],
            cwd=root,
        )
    if result.returncode not in (0, 1) or not result.stdout:
        return Scan([], [f"semgrep failed: {result.stderr.decode(errors='replace').strip()[:500]}"])
    output = json.loads(result.stdout)
    problems = [f"semgrep: {error.get('message', error)}"[:500] for error in output.get("errors", [])]
    findings = {
        Finding(
            tool="semgrep",
            rule=item["check_id"].rsplit(".", 1)[-1],
            path=item["path"],
            line=item["start"]["line"],
            message=" ".join(item["extra"]["message"].split()),
            code=line_at(versions[item["path"]], item["start"]["line"]),
        )
        for item in output.get("results", [])
    }
    return Scan(sorted(findings, key=lambda finding: (finding.path, finding.line)), problems)


def ruff_configured(project: Path) -> bool:
    pyproject = project / "pyproject.toml"
    has_section = pyproject.is_file() and "[tool.ruff" in pyproject.read_text(encoding="utf-8", errors="replace")
    return has_section or (project / "ruff.toml").is_file() or (project / ".ruff.toml").is_file()


def ruff_scan(project: Path, rel: str, content: bytes) -> Scan:
    if Path(rel).suffix not in RUFF_SUFFIXES or not ruff_configured(project):
        return Scan([], [])
    if shutil.which("ruff") is None:
        return Scan([], ["ruff is not installed: the project's ruff rules were not checked"])
    result = run_tool(["ruff", "check", "--output-format", "json", "--stdin-filename", rel, "-"], cwd=project, stdin=content)
    if result.returncode not in (0, 1):
        return Scan([], [f"ruff failed: {result.stderr.decode(errors='replace').strip()[:500]}"])
    findings = [
        Finding("ruff", item["code"] or "syntax", rel, item["location"]["row"], item["message"], line_at(content, item["location"]["row"]))
        for item in json.loads(result.stdout)
    ]
    return Scan(findings, [])


def eslint_scan(project: Path, rel: str, content: bytes) -> Scan:
    eslint = project / "node_modules" / ".bin" / "eslint"
    configured = any((project / name).is_file() for name in ESLINT_CONFIGS)
    if Path(rel).suffix not in ESLINT_SUFFIXES or not eslint.is_file() or not configured:
        return Scan([], [])
    result = run_tool([str(eslint), "--format", "json", "--stdin", "--stdin-filename", rel], cwd=project, stdin=content)
    if result.returncode not in (0, 1):
        return Scan([], [f"eslint failed: {result.stderr.decode(errors='replace').strip()[:500]}"])
    findings = [
        Finding("eslint", message.get("ruleId") or "parse", rel, message.get("line", 0), message["message"], line_at(content, message.get("line", 0)))
        for report in json.loads(result.stdout)
        for message in report["messages"]
    ]
    return Scan(findings, [])


def scan(project: Path, versions: dict[str, bytes]) -> Scan:
    scans = [semgrep_scan(project, versions)]
    for rel, content in versions.items():
        scans += [ruff_scan(project, rel, content), eslint_scan(project, rel, content)]
    return Scan([f for s in scans for f in s.findings], [p for s in scans for p in s.problems])


def unchanged_lines(before: bytes, after: bytes) -> dict[int, int]:
    """Maps each line number in `after` that the edit left untouched to its number in `before`."""
    matcher = SequenceMatcher(None, before.decode(errors="replace").splitlines(), after.decode(errors="replace").splitlines(), autojunk=False)
    return {
        block.b + offset + 1: block.a + offset + 1
        for block in matcher.get_matching_blocks()
        for offset in range(block.size)
    }


def new_in(now: list[Finding], before: list[Finding], line_map: dict[int, int]) -> list[Finding]:
    """Findings of `now` absent from `before`. A finding on an untouched line matches the one on the same original
    line; the rest are matched by rule and code, so code that only moved does not count as new."""
    pending = Counter((f.tool, f.rule, f.line) for f in before)
    unmatched = []
    for finding in now:
        original = (finding.tool, finding.rule, line_map.get(finding.line, -1))
        if pending[original] > 0:
            pending[original] -= 1
        else:
            unmatched.append(finding)
    leftovers = Counter(f.identity for f in before if pending[(f.tool, f.rule, f.line)] > 0)
    introduced = []
    for finding in unmatched:
        if leftovers[finding.identity] > 0:
            leftovers[finding.identity] -= 1
        else:
            introduced.append(finding)
    return introduced


def introduced_findings(project: Path, session: Session, files: list[Path]) -> Scan:
    """Findings in the current content of the files that their original content did not have."""
    current = {str(path.relative_to(project)): path.read_bytes() for path in files if path.is_file()}
    originals = {}
    for path in files:
        rel = str(path.relative_to(project))
        content = session.original(path)
        if content is not None and rel in current:
            originals[rel] = content
    with ThreadPoolExecutor(max_workers=2) as pool:
        now_future, before_future = pool.submit(scan, project, current), pool.submit(scan, project, originals)
        now, before = now_future.result(), before_future.result()
    introduced = []
    for rel in current:
        line_map = unchanged_lines(originals[rel], current[rel]) if rel in originals else {}
        introduced += new_in(
            [f for f in now.findings if f.path == rel],
            [f for f in before.findings if f.path == rel],
            line_map,
        )
    return Scan(introduced, sorted(set(now.problems + before.problems)))


@dataclass
class TestRun:
    failure: str | None
    problems: list[str]


def project_test_command(project: Path) -> tuple[str | None, list[str]]:
    config = project / PROJECT_CONFIG
    if not config.is_file():
        return None, []
    try:
        checks = tomllib.loads(config.read_text(encoding="utf-8")).get("checks", {})
    except tomllib.TOMLDecodeError as error:
        return None, [f"{PROJECT_CONFIG} is not valid TOML, its tests did not run: {error}"]
    command = checks.get("tests") if isinstance(checks, dict) else None
    return (command, []) if isinstance(command, str) and command.strip() else (None, [])


def run_project_tests(project: Path, session: Session, files: list[Path]) -> TestRun:
    """Runs the project's fast tests unless they already passed with the files as they are now."""
    command, problems = project_test_command(project)
    if command is None:
        return TestRun(None, problems)
    fingerprint = session.fingerprint(files)
    if session.tests_passed_for() == fingerprint:
        return TestRun(None, [])
    try:
        result = subprocess.run(command, shell=True, cwd=project, capture_output=True, timeout=TESTS_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return TestRun(
            f"`{command}` did not finish in {TESTS_TIMEOUT_SECONDS}s. The tests in {PROJECT_CONFIG} must be the fast suite; "
            "tell the user if it is too slow.",
            [],
        )
    if result.returncode == 0:
        session.remember_tests_passed(fingerprint)
        return TestRun(None, [])
    output = (result.stdout + result.stderr).decode(errors="replace").splitlines()[-TEST_OUTPUT_LINES:]
    return TestRun(f"`{command}` failed (exit code {result.returncode}). Last lines of its output:\n" + "\n".join(output), [])


def describe(findings: list[Finding]) -> str:
    return "\n".join(f"- {f.path}:{f.line} [{f.tool}/{f.rule}] {f.message}" for f in findings)


def edited_file(event: dict, project: Path) -> Path | None:
    tool_input = event.get("tool_input") or {}
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not raw:
        return None
    path = Path(raw) if Path(raw).is_absolute() else Path(event.get("cwd") or project) / raw
    path = path.resolve()
    return path if path.is_relative_to(project) else None


def emit(payload: dict) -> None:
    print(json.dumps(payload))


def main(mode: str) -> None:
    event = json.load(sys.stdin)
    session_id = event.get("session_id")
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd")
    if not session_id or not project_dir:
        return
    project = Path(project_dir).resolve()
    session = Session(session_id)

    if mode == "pre-edit":
        path = edited_file(event, project)
        if path is not None:
            session.remember_original(path)

    elif mode == "post-edit":
        path = edited_file(event, project)
        if path is None or not session.is_tracked(path):
            return
        result = introduced_findings(project, session, [path])
        if result.findings:
            emit({
                "decision": "block",
                "reason": "This edit introduced findings from the deterministic checks:\n"
                + describe(result.findings)
                + "\nFix the cause. Do not suppress a finding (nosemgrep, noqa, eslint-disable) or work around the rule; "
                "if you think the rule is wrong here, tell the user why.",
            })

    elif mode == "stop":
        if not event.get("stop_hook_active"):
            session.reset_stop_blocks()
        files = [path for path in session.tracked_files() if path.is_relative_to(project)]
        if not files:
            return
        result = introduced_findings(project, session, files)
        tests = run_project_tests(project, session, files)
        problems = session.first_report_of(result.problems + tests.problems)
        notice = {"systemMessage": "quality-gate: " + "; ".join(problems)} if problems else {}
        failures = []
        if result.findings:
            failures.append("Findings from the deterministic checks:\n" + describe(result.findings))
        if tests.failure:
            failures.append(f"The project's fast tests ({PROJECT_CONFIG}) fail:\n" + tests.failure)
        if not failures:
            session.reset_stop_blocks()
            if notice:
                emit(notice)
            return
        if session.count_stop_block() > MAX_STOP_BLOCKS:
            emit({"systemMessage": f"quality-gate: still failing after {MAX_STOP_BLOCKS} attempts:\n" + "\n\n".join(failures)})
            return
        emit({
            "decision": "block",
            "reason": "The code changed in this session does not pass its checks.\n\n"
            + "\n\n".join(failures)
            + "\n\nFix the cause before finishing. Do not suppress a finding, and do not skip, relax or edit a test "
            "to make it pass. If a failure predates your changes or a rule is wrong here, tell the user instead.",
            **notice,
        })

    else:
        print(f"quality-gate.py: unknown mode '{mode}'", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
