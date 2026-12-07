"""Configuration loader and cross-path project profile resolver."""

import copy
import fnmatch
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


PLATFORM_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_CONFIG: Dict[str, Any] = {
    "project_name": "",
    "profile": "auto",
    "fail_on": "error",
    "format_severity": "warning",
    "exclude": [
        ".git/**",
        ".quality-reports/**",
        "build/**",
        "out/**",
        "images/**",
        "components/yocto/**",
        "third_party/**",
        "thirdparty/**",
        "**/third_party/**",
        "**/thirdparty/**",
        "**/lvgl/**",
        "**/lv_drivers/**",
    ],
    "path_profiles": [
        {"pattern": "project-spec/meta-user/recipes-modules/**", "profile": "petalinux-driver"},
        {"pattern": "drivers/**", "profile": "petalinux-driver"},
        {"pattern": "ui/**", "profile": "lvgl-ui"},
        {"pattern": "src/**", "profile": "lvgl-ui"},
    ],
    "hygiene": {
        "max_file_size_mb": 5,
        "check_crlf": True,
        "check_secrets": True,
        "check_conflict_markers": True,
    },
    "cpp": {
        "compile_commands_dir": "build",
        "extra_include_dirs": [],
    },
    "petalinux": {
        "kernel_dir": "",
        "arch": "arm64",
        "cross_compile": "aarch64-linux-gnu-",
        "checkpatch_extra_args": [],
    },
    "valgrind": {
        "enabled": False,
        "run_on_commit": False,
        "targets": [],
        "suppressions": "",
        "treat_still_reachable_as": "warning",
    },
    "report_dir": ".quality-reports",
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = v
    return merged


def _match_glob(rel_posix: str, pattern: str) -> bool:
    """Match a POSIX relative path against a glob pattern supporting **."""
    pattern = pattern.lstrip("./")
    if fnmatch.fnmatch(rel_posix, pattern):
        return True
    if pattern.endswith("/**"):
        prefix = pattern[:-3]
        if rel_posix == prefix or rel_posix.startswith(prefix + "/"):
            return True
    if pattern.startswith("**/"):
        sub = pattern[3:]
        if _match_glob(rel_posix, sub):
            return True
        parts = rel_posix.split("/")
        for idx in range(1, len(parts)):
            if _match_glob("/".join(parts[idx:]), sub):
                return True
    return False


def is_excluded(rel_path: str, exclude_patterns: List[str]) -> bool:
    rel_posix = rel_path.replace(os.sep, "/").lstrip("./")
    for pat in exclude_patterns:
        if _match_glob(rel_posix, pat):
            return True
    return False


def detect_project_profile(project_root: Path) -> str:
    """Heuristic auto-detection when no .quality.yaml is present."""
    has_driver = False
    has_ui = False

    if (project_root / "project-spec" / "meta-user" / "recipes-modules").exists():
        has_driver = True
    if (project_root / "drivers").exists():
        has_driver = True
    if (project_root / "ui").exists() or (project_root / "lvgl").exists():
        has_ui = True

    # Quick scan of top 2 levels of source files
    for dirpath, dirnames, filenames in os.walk(str(project_root)):
        rel = os.path.relpath(dirpath, str(project_root))
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        dirnames[:] = [d for d in dirnames if d not in (".git", "build", "third_party", "lvgl", "images")]
        if depth > 3:
            dirnames[:] = []
            continue
        for fname in filenames:
            ext = Path(fname).suffix.lower()
            if ext in (".cpp", ".cc", ".cxx", ".hpp"):
                has_ui = True
            elif ext == ".c":
                fpath = Path(dirpath) / fname
                try:
                    head = fpath.read_text(encoding="utf-8", errors="ignore")[:4096]
                    if "MODULE_LICENSE" in head or "<linux/module.h>" in head or "<linux/kernel.h>" in head:
                        has_driver = True
                    elif "lvgl.h" in head or "lv_obj_" in head:
                        has_ui = True
                except OSError:
                    pass
        if has_driver and has_ui:
            return "mixed"

    if has_driver:
        return "petalinux-driver"
    if has_ui:
        return "lvgl-ui"
    return "lvgl-ui"


def load_config(project_root: Path, profile_override: Optional[str] = None) -> Dict[str, Any]:
    cfg_file = project_root / ".quality.yaml"
    user_cfg: Dict[str, Any] = {}
    if cfg_file.is_file():
        with cfg_file.open("r", encoding="utf-8") as f:
            user_cfg = yaml.safe_load(f) or {}

    cfg = _deep_merge(DEFAULT_CONFIG, user_cfg)
    if not cfg.get("project_name"):
        cfg["project_name"] = project_root.name

    if profile_override:
        cfg["profile"] = profile_override
    elif cfg.get("profile") in ("", "auto", None):
        cfg["profile"] = detect_project_profile(project_root)

    return cfg


def resolve_file_profile(rel_path: str, cfg: Dict[str, Any]) -> str:
    """Resolve which profile applies to a specific file."""
    top_profile = cfg.get("profile", "lvgl-ui")
    if top_profile != "mixed":
        return top_profile

    rel_posix = rel_path.replace(os.sep, "/").lstrip("./")
    for rule in cfg.get("path_profiles", []):
        pat = rule.get("pattern", "")
        prof = rule.get("profile", "")
        if pat and prof and _match_glob(rel_posix, pat):
            return prof

    # Fallback heuristic for C files in mixed repos
    return "lvgl-ui"
