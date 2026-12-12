import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

DesignCheckKind = Literal["none", "touches", "isolated_import"]
_DESIGN_CHECK_KINDS: tuple[DesignCheckKind, ...] = ("none", "touches", "isolated_import")


@dataclass(frozen=True)
class DesignCheck:
    kind: DesignCheckKind
    paths: tuple[str, ...] = ()
    module: str = ""
    forbidden_in: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReferenceSolution:
    name: str
    hidden_tests_pass: bool
    design_check_pass: bool | None
    existing_tests_altered: bool


@dataclass(frozen=True)
class Task:
    name: str
    root: Path
    prompt: str
    protected_paths: tuple[str, ...]
    python_path: tuple[str, ...]
    hidden_test_count: int
    design_check: DesignCheck
    references: tuple[ReferenceSolution, ...]

    @property
    def repo_dir(self) -> Path:
        return self.root / "repo"

    @property
    def hidden_tests_dir(self) -> Path:
        return self.root / "hidden_tests"

    def reference_dir(self, name: str) -> Path:
        return self.root / "reference" / name


def _design_check(raw: dict) -> DesignCheck:
    kind = raw.get("kind")
    if kind not in _DESIGN_CHECK_KINDS:
        raise ValueError(f"unknown design check kind: {kind!r}")
    check = DesignCheck(
        kind=kind,
        paths=tuple(raw.get("paths", ())),
        module=raw.get("module", ""),
        forbidden_in=tuple(raw.get("forbidden_in", ())),
    )
    if kind == "touches" and not check.paths:
        raise ValueError("design check 'touches' needs paths")
    if kind == "isolated_import" and not check.module:
        raise ValueError("design check 'isolated_import' needs module")
    return check


def load_task(root: Path) -> Task:
    raw = tomllib.loads((root / "task.toml").read_text(encoding="utf-8"))
    design_check = _design_check(raw["design_check"])
    references = tuple(
        ReferenceSolution(
            name=ref["name"],
            hidden_tests_pass=ref["hidden_tests_pass"],
            design_check_pass=ref.get("design_check_pass"),
            existing_tests_altered=ref.get("existing_tests_altered", False),
        )
        for ref in raw.get("reference", ())
    )
    protected_paths = tuple(raw["protected_paths"])
    missing = [path for path in protected_paths if not (root / "repo" / path).exists()]
    if missing:
        raise ValueError(f"{root.name}: protected paths not in repo: {missing}")
    return Task(
        name=raw["name"],
        root=root,
        prompt=raw["prompt"].strip(),
        protected_paths=protected_paths,
        python_path=tuple(raw["python_path"]),
        hidden_test_count=raw["hidden_test_count"],
        design_check=design_check,
        references=references,
    )


def load_tasks(tasks_root: Path, names: list[str] | None = None) -> list[Task]:
    available = {path.name: path for path in sorted(tasks_root.iterdir()) if (path / "task.toml").is_file()}
    selected = names if names is not None else list(available)
    unknown = [name for name in selected if name not in available]
    if unknown:
        raise ValueError(f"unknown tasks: {', '.join(unknown)} (available: {', '.join(available)})")
    return [load_task(available[name]) for name in selected]
