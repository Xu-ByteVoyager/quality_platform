"""Script checker: ShellCheck for shell scripts and syntax/flake8 for Python."""

import json
import py_compile
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

from core.models import Issue


def check_scripts(project_root: Path, rel_files: List[str]) -> Tuple[List[Issue], List[str]]:
    issues: List[Issue] = []
    skipped: List[str] = []

    sh_files = [f for f in rel_files if Path(f).suffix.lower() in (".sh", ".bash")]
    py_files = [f for f in rel_files if Path(f).suffix.lower() == ".py"]

    # ShellCheck
    if sh_files:
        sc = shutil.which("shellcheck")
        if not sc:
            skipped.append("shellcheck (not installed; run: sudo apt install -y shellcheck)")
        else:
            abs_files = [str(project_root / f) for f in sh_files]
            proc = subprocess.run(
                [sc, "--format=json"] + abs_files,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
            if proc.stdout.strip():
                try:
                    data = json.loads(proc.stdout)
                    for item in data:
                        level = item.get("level", "warning").lower()
                        sev = "error" if level == "error" else "warning"
                        fpath = Path(item.get("file", ""))
                        try:
                            rel = str(fpath.resolve().relative_to(project_root.resolve()))
                        except ValueError:
                            rel = str(fpath)
                        issues.append(Issue(
                            tool="shellcheck",
                            severity=sev,
                            file=rel,
                            line=int(item.get("line", 0)),
                            column=int(item.get("column", 0)),
                            rule_id=f"SC{item.get('code', '')}",
                            message=item.get("message", ""),
                        ))
                except json.JSONDecodeError:
                    pass

    # Python syntax check (always available) + optional flake8
    for rel in py_files:
        fpath = project_root / rel
        try:
            py_compile.compile(str(fpath), doraise=True)
        except py_compile.PyCompileError as exc:
            issues.append(Issue(
                tool="python-syntax",
                severity="error",
                file=rel,
                line=getattr(exc.exc_value, "lineno", 0) or 0,
                rule_id="SYNTAX_ERROR",
                message=str(exc.msg),
            ))

    if py_files:
        flake8 = shutil.which("flake8")
        if flake8:
            abs_files = [str(project_root / f) for f in py_files]
            proc = subprocess.run(
                [flake8, "--max-line-length=120", "--format=%(path)s:%(row)d:%(col)d:%(code)s:%(text)s"] + abs_files,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )
            for line in proc.stdout.splitlines():
                parts = line.split(":", 4)
                if len(parts) == 5:
                    p, row, col, code, msg = parts
                    try:
                        rel = str(Path(p).resolve().relative_to(project_root.resolve()))
                    except ValueError:
                        rel = p
                    sev = "error" if code.startswith("E9") or code.startswith("F82") else "warning"
                    issues.append(Issue(
                        tool="flake8",
                        severity=sev,
                        file=rel,
                        line=int(row),
                        column=int(col),
                        rule_id=code,
                        message=msg.strip(),
                    ))

    return issues, skipped
