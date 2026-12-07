"""Main quality inspection engine supporting cross-path and mixed projects."""

import os
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from checkers.driver_checker import check_petalinux_driver
from checkers.dynamic_checker import check_valgrind
from checkers.hygiene_checker import check_hygiene
from checkers.lvgl_cpp_checker import check_lvgl_cpp, fix_cpp_format
from checkers.script_checker import check_scripts
from core.config import is_excluded, load_config, resolve_file_profile
from core.models import CheckResult
from reporters.report_gen import write_reports


def _git_files(project_root: Path, staged_only: bool) -> Optional[List[str]]:
    """Return list of relative file paths from git, or None if not a git repo."""
    if not (project_root / ".git").exists():
        # Could be inside a subdirectory of a git repo
        chk = subprocess.run(
            ["git", "-C", str(project_root), "rev-parse", "--is-inside-work-tree"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if chk.returncode != 0:
            return None

    if staged_only:
        cmd = ["git", "-C", str(project_root), "diff", "--cached", "--name-only", "--diff-filter=ACMR"]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        if proc.returncode != 0:
            return None
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]

    # Modified + untracked (non-ignored)
    cmd1 = ["git", "-C", str(project_root), "diff", "--name-only", "--diff-filter=ACMR", "HEAD"]
    p1 = subprocess.run(cmd1, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    files = set()
    if p1.returncode == 0:
        files.update(line.strip() for line in p1.stdout.splitlines() if line.strip())
    else:
        # Repo with no commits yet -> check staged
        p_st = subprocess.run(
            ["git", "-C", str(project_root), "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        if p_st.returncode == 0:
            files.update(line.strip() for line in p_st.stdout.splitlines() if line.strip())

    cmd2 = ["git", "-C", str(project_root), "ls-files", "--others", "--exclude-standard"]
    p2 = subprocess.run(cmd2, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    if p2.returncode == 0:
        files.update(line.strip() for line in p2.stdout.splitlines() if line.strip())

    return sorted(files)


def _walk_all_files(project_root: Path, exclude_patterns: List[str]) -> List[str]:
    result: List[str] = []
    for dirpath, dirnames, filenames in os.walk(str(project_root)):
        rel_dir = os.path.relpath(dirpath, str(project_root))
        if rel_dir == ".":
            rel_dir = ""
        # Prune excluded directories early for speed
        kept_dirs = []
        for d in dirnames:
            sub_rel = f"{rel_dir}/{d}" if rel_dir else d
            if not is_excluded(sub_rel + "/dummy", exclude_patterns) and not is_excluded(sub_rel, exclude_patterns):
                kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fn in filenames:
            rel = f"{rel_dir}/{fn}" if rel_dir else fn
            if not is_excluded(rel, exclude_patterns):
                result.append(rel)
    return sorted(result)


def collect_target_files(
    project_root: Path,
    cfg: Dict,
    explicit_targets: Optional[List[str]] = None,
    staged: bool = False,
    check_all: bool = False,
) -> List[str]:
    exclude_patterns = cfg.get("exclude", [])
    raw_files: List[str] = []

    if explicit_targets:
        for t in explicit_targets:
            p = Path(t)
            abs_p = p.resolve() if p.is_absolute() else (project_root / p).resolve()
            if abs_p.is_file():
                try:
                    rel = str(abs_p.relative_to(project_root.resolve()))
                except ValueError:
                    rel = str(abs_p)
                raw_files.append(rel)
            elif abs_p.is_dir():
                for dp, _, fns in os.walk(str(abs_p)):
                    for fn in fns:
                        fp = Path(dp) / fn
                        try:
                            rel = str(fp.resolve().relative_to(project_root.resolve()))
                        except ValueError:
                            rel = str(fp)
                        raw_files.append(rel)
    elif check_all:
        raw_files = _walk_all_files(project_root, exclude_patterns)
    elif staged:
        git_res = _git_files(project_root, staged_only=True)
        raw_files = git_res if git_res is not None else _walk_all_files(project_root, exclude_patterns)
    else:
        # Default: incremental modified/untracked if git repo has changes, else full scan
        git_res = _git_files(project_root, staged_only=False)
        if git_res is not None and len(git_res) > 0:
            raw_files = git_res
        else:
            raw_files = _walk_all_files(project_root, exclude_patterns)

    filtered: List[str] = []
    for rel in sorted(set(raw_files)):
        if is_excluded(rel, exclude_patterns):
            continue
        if (project_root / rel).is_file():
            filtered.append(rel)
    return filtered


def run_check(
    project_root: Path,
    explicit_targets: Optional[List[str]] = None,
    staged: bool = False,
    check_all: bool = False,
    profile_override: Optional[str] = None,
    run_dynamic: bool = False,
    strict: bool = False,
    no_report: bool = False,
) -> CheckResult:
    t0 = time.time()
    project_root = project_root.resolve()
    cfg = load_config(project_root, profile_override=profile_override)

    fail_on = "warning" if strict else cfg.get("fail_on", "error")
    rel_files = collect_target_files(
        project_root,
        cfg,
        explicit_targets=explicit_targets,
        staged=staged,
        check_all=check_all,
    )

    result = CheckResult(
        project_name=cfg["project_name"],
        project_root=str(project_root),
        profile=cfg["profile"],
        checked_files=rel_files,
        fail_on=fail_on,
    )

    if rel_files:
        # Stage 1: Hygiene
        result.issues.extend(check_hygiene(project_root, rel_files, cfg))

        # Route files by profile
        driver_files: List[str] = []
        ui_files: List[str] = []
        for rel in rel_files:
            fprof = resolve_file_profile(rel, cfg)
            if fprof == "petalinux-driver":
                driver_files.append(rel)
            elif fprof == "lvgl-ui":
                ui_files.append(rel)

        # Stage 2: Domain static analysis
        if ui_files:
            iss, skp = check_lvgl_cpp(project_root, ui_files, cfg)
            result.issues.extend(iss)
            result.skipped_tools.extend(skp)

        if driver_files:
            iss, skp = check_petalinux_driver(project_root, driver_files, cfg)
            result.issues.extend(iss)
            result.skipped_tools.extend(skp)

        # Scripts (Shell / Python) across all profiles
        s_iss, s_skp = check_scripts(project_root, rel_files)
        result.issues.extend(s_iss)
        result.skipped_tools.extend(s_skp)

    # Filter out any issues originating from excluded third-party/build headers
    exclude_patterns = cfg.get("exclude", [])
    if exclude_patterns and result.issues:
        result.issues = [
            iss for iss in result.issues
            if not is_excluded(iss.file, exclude_patterns)
        ]

    # Stage 3: Valgrind dynamic check (if explicitly requested or enabled on commit)
    vg_cfg = cfg.get("valgrind", {})
    should_run_vg = run_dynamic or (staged and vg_cfg.get("enabled") and vg_cfg.get("run_on_commit"))
    if should_run_vg:
        v_iss, v_skp = check_valgrind(project_root, cfg)
        result.issues.extend(v_iss)
        result.skipped_tools.extend(v_skp)

    result.duration_sec = time.time() - t0
    result.compute_pass()

    if not no_report:
        rdir = Path(cfg.get("report_dir", ".quality-reports"))
        if not rdir.is_absolute():
            rdir = project_root / rdir
        write_reports(result, rdir)

    return result


def run_fix(
    project_root: Path,
    explicit_targets: Optional[List[str]] = None,
    staged: bool = False,
    check_all: bool = False,
    profile_override: Optional[str] = None,
) -> List[str]:
    project_root = project_root.resolve()
    cfg = load_config(project_root, profile_override=profile_override)
    rel_files = collect_target_files(
        project_root,
        cfg,
        explicit_targets=explicit_targets,
        staged=staged,
        check_all=check_all,
    )

    ui_files = [f for f in rel_files if resolve_file_profile(f, cfg) == "lvgl-ui"]
    drv_files = [f for f in rel_files if resolve_file_profile(f, cfg) == "petalinux-driver"]

    modified: List[str] = []
    if ui_files:
        modified.extend(fix_cpp_format(project_root, ui_files, profile_name="lvgl-ui"))
    if drv_files:
        modified.extend(fix_cpp_format(project_root, drv_files, profile_name="petalinux-driver"))
    return sorted(set(modified))
