"""LVGL / C / C++ UI static checker: clang-format, cppcheck, clang-tidy."""

import json
import re
import shlex
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.config import PLATFORM_ROOT
from core.models import Issue


C_CPP_SOURCE_EXTS = {".c", ".cpp", ".cc", ".cxx"}
C_CPP_HEADER_EXTS = {".h", ".hpp", ".hh", ".hxx"}
C_CPP_ALL_EXTS = C_CPP_SOURCE_EXTS | C_CPP_HEADER_EXTS

CLANG_TIDY_RE = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):(?P<col>\d+):\s+(?P<sev>error|warning|note):\s+(?P<msg>.+?)(?:\s+\[(?P<rule>[^\]]+)\])?$"
)


def _format_assume_filename(project_root: Path, profile_name: str, file_ext: str) -> str:
    """Use project's .clang-format if present, otherwise platform profile's .clang-format."""
    if (project_root / ".clang-format").is_file():
        return str(project_root / f"dummy{file_ext}")
    return str(PLATFORM_ROOT / "profiles" / profile_name / f"dummy{file_ext}")


def _run_clang_format_content(fpath: Path, assume_file: str) -> Optional[str]:
    cf = shutil.which("clang-format")
    if not cf:
        return None
    try:
        raw = fpath.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    proc = subprocess.run(
        [cf, "-style=file", f"-assume-filename={assume_file}"],
        input=raw,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def fix_cpp_format(project_root: Path, rel_files: List[str], profile_name: str = "lvgl-ui") -> List[str]:
    """Auto-format C/C++ files in-place using clang-format. Returns list of modified files."""
    modified: List[str] = []
    if not shutil.which("clang-format"):
        return modified
    for rel in rel_files:
        fpath = project_root / rel
        if fpath.suffix.lower() not in C_CPP_ALL_EXTS or not fpath.is_file():
            continue
        assume = _format_assume_filename(project_root, profile_name, fpath.suffix)
        original = fpath.read_text(encoding="utf-8", errors="ignore")
        formatted = _run_clang_format_content(fpath, assume)
        if formatted is not None and formatted != original:
            fpath.write_text(formatted, encoding="utf-8")
            modified.append(rel)
    return modified


def _first_diff_line(a: str, b: str) -> int:
    a_lines = a.splitlines()
    b_lines = b.splitlines()
    for idx, (la, lb) in enumerate(zip(a_lines, b_lines), start=1):
        if la != lb:
            return idx
    return min(len(a_lines), len(b_lines)) + 1


def _find_compile_commands(project_root: Path, cfg: Dict[str, Any]) -> Optional[Path]:
    cc_dir = cfg.get("cpp", {}).get("compile_commands_dir", "build")
    candidates = []
    if cc_dir:
        p = Path(cc_dir)
        candidates.append(p if p.is_absolute() else project_root / p)
    candidates.extend([project_root / "build", project_root])
    for d in candidates:
        if (d / "compile_commands.json").is_file():
            return d
    return None


def _query_compiler_isystems(compiler: str, extra_flags: List[str], lang: str = "c++") -> List[str]:
    """Query a GCC/cross-GCC compiler for its built-in system include directories."""
    cmd = [compiler] + extra_flags + ["-E", "-x", lang, "-", "-v"]
    try:
        proc = subprocess.run(
            cmd,
            input="",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    dirs: List[str] = []
    in_block = False
    for line in proc.stderr.splitlines():
        s = line.strip()
        if s.startswith("#include <...> search starts here:"):
            in_block = True
            continue
        if in_block:
            if s.startswith("End of search list."):
                break
            path_str = s.split(" (")[0].strip()
            if path_str and Path(path_str).is_dir():
                dirs.append(str(Path(path_str).resolve()))
    return dirs


def _extract_isystems_from_cc(cc_dir: Path) -> List[str]:
    """Auto-discover cross-compiler / GCC C++ system headers from compile_commands.json."""
    cc_file = cc_dir / "compile_commands.json"
    if not cc_file.is_file():
        return []
    try:
        entries = json.loads(cc_file.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(entries, list) or not entries:
        return []

    # Prefer a C++ compiler entry so C++ STL (<iostream>, <vector>, etc.) paths are included
    chosen_tokens: List[str] = []
    for entry in entries:
        args = entry.get("arguments")
        if not args and entry.get("command"):
            try:
                args = shlex.split(entry["command"])
            except ValueError:
                args = []
        if not args:
            continue
        comp = args[0]
        if not chosen_tokens:
            chosen_tokens = args
        if any(k in Path(comp).name.lower() for k in ("g++", "c++", "clang++")):
            chosen_tokens = args
            break

    if not chosen_tokens:
        return []

    compiler = chosen_tokens[0]
    sysroot_flags: List[str] = []
    for idx, tok in enumerate(chosen_tokens[1:], start=1):
        if tok.startswith("--sysroot="):
            sysroot_flags.append(tok)
        elif tok == "--sysroot" and idx + 1 < len(chosen_tokens):
            sysroot_flags.extend(["--sysroot", chosen_tokens[idx + 1]])

    # Query cross-compiler directly; if it's a C compiler, try sibling g++ first
    isystems: List[str] = []
    comp_name = Path(compiler).name
    if comp_name.endswith("gcc") and not comp_name.endswith("g++"):
        gxx = str(Path(compiler).with_name(comp_name[:-3] + "g++"))
        if shutil.which(gxx) or Path(gxx).is_file():
            isystems = _query_compiler_isystems(gxx, sysroot_flags, lang="c++")
    if not isystems and (shutil.which(compiler) or Path(compiler).is_file()):
        isystems = _query_compiler_isystems(compiler, sysroot_flags, lang="c++")

    # Fallback to host g++ if cross-compiler binary is not directly callable
    if not isystems and shutil.which("g++"):
        isystems = _query_compiler_isystems("g++", [], lang="c++")

    return isystems


def _is_cpp_file(fpath: Path) -> bool:
    ext = fpath.suffix.lower()
    if ext in (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"):
        return True
    if ext == ".h":
        try:
            head = fpath.read_text(encoding="utf-8", errors="ignore")[:8192]
            if any(tok in head for tok in ("class ", "namespace ", "std::", "template<", "template <", "#include <iostream>", "#include <vector>", "#include <string>", "#include <memory>", "public:", "private:")):
                return True
        except OSError:
            pass
    return False


def _run_cppcheck_batch(
    cppcheck_bin: str,
    project_root: Path,
    rel_files: List[str],
    lang: str,
    supp_file: Path,
    inc_flags: List[str],
) -> List[Issue]:
    issues: List[Issue] = []
    if not rel_files:
        return issues
    cmd = [
        cppcheck_bin,
        f"--language={lang}",
        "--enable=warning,style,performance,portability",
        "--inline-suppr",
        "--xml",
        "--xml-version=2",
        f"--suppressions-list={supp_file}",
    ] + inc_flags + [str(project_root / f) for f in rel_files]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    xml_out = proc.stderr.strip()
    if not xml_out:
        return issues
    try:
        root = ET.fromstring(xml_out)
        for err in root.findall(".//error"):
            err_id = err.attrib.get("id", "cppcheck")
            if err_id in ("missingIncludeSystem", "missingInclude", "unmatchedSuppression", "toomanyconfigs"):
                continue
            raw_sev = err.attrib.get("severity", "warning").lower()
            sev = "error" if raw_sev == "error" else "warning"
            msg = err.attrib.get("msg", "")
            loc = err.find("location")
            if loc is not None:
                fpath_str = loc.attrib.get("file", "")
                line_no = int(loc.attrib.get("line", "0") or 0)
                col_no = int(loc.attrib.get("column", "0") or 0)
                try:
                    rel = str(Path(fpath_str).resolve().relative_to(project_root.resolve()))
                except ValueError:
                    rel = fpath_str
            else:
                rel = rel_files[0]
                line_no, col_no = 0, 0
            issues.append(Issue(
                tool="cppcheck",
                severity=sev,
                file=rel,
                line=line_no,
                column=col_no,
                rule_id=err_id,
                message=msg,
            ))
    except ET.ParseError:
        pass
    return issues


def check_lvgl_cpp(
    project_root: Path,
    rel_files: List[str],
    cfg: Dict[str, Any],
) -> Tuple[List[Issue], List[str]]:
    issues: List[Issue] = []
    skipped: List[str] = []

    target_files = [f for f in rel_files if Path(f).suffix.lower() in C_CPP_ALL_EXTS]
    if not target_files:
        return issues, skipped

    format_sev = cfg.get("format_severity", "warning").lower()
    if format_sev not in ("warning", "error"):
        format_sev = "warning"

    # 1. clang-format (default: Warning)
    if not shutil.which("clang-format"):
        skipped.append("clang-format (not installed)")
    else:
        for rel in target_files:
            fpath = project_root / rel
            if not fpath.is_file():
                continue
            assume = _format_assume_filename(project_root, "lvgl-ui", fpath.suffix)
            original = fpath.read_text(encoding="utf-8", errors="ignore")
            formatted = _run_clang_format_content(fpath, assume)
            if formatted is not None and formatted != original:
                line_no = _first_diff_line(original, formatted)
                issues.append(Issue(
                    tool="clang-format",
                    severity=format_sev,
                    file=rel,
                    line=line_no,
                    rule_id="FORMAT_STYLE",
                    message="Code formatting does not match lvgl-ui style standard",
                    suggestion=f"Run: qc fix -p {project_root}",
                ))

    # 2. cppcheck (split C vs C++ so C++ .h/.hpp headers are not misparsed as C)
    cppcheck_bin = shutil.which("cppcheck")
    if not cppcheck_bin:
        skipped.append("cppcheck (not installed)")
    else:
        supp_file = PLATFORM_ROOT / "profiles" / "lvgl-ui" / "cppcheck-suppressions.txt"
        inc_flags: List[str] = []
        inc_dirs = list(cfg.get("cpp", {}).get("extra_include_dirs", []))
        if (project_root / "include").is_dir():
            inc_dirs.append(str(project_root / "include"))
        for inc in inc_dirs:
            inc_path = Path(inc) if Path(inc).is_absolute() else project_root / inc
            if inc_path.is_dir():
                inc_flags.append(f"-I{inc_path}")

        cpp_files = [f for f in target_files if _is_cpp_file(project_root / f)]
        c_files = [f for f in target_files if f not in cpp_files]
        issues.extend(_run_cppcheck_batch(cppcheck_bin, project_root, c_files, "c", supp_file, inc_flags))
        issues.extend(_run_cppcheck_batch(cppcheck_bin, project_root, cpp_files, "c++", supp_file, inc_flags))

    # 3. clang-tidy (run on source files .c/.cpp/.cc/.cxx)
    source_files = [f for f in target_files if Path(f).suffix.lower() in C_CPP_SOURCE_EXTS]
    clang_tidy_bin = shutil.which("clang-tidy")
    if source_files:
        if not clang_tidy_bin:
            skipped.append("clang-tidy (not installed)")
        else:
            tidy_cfg_file = (
                project_root / ".clang-tidy"
                if (project_root / ".clang-tidy").is_file()
                else PLATFORM_ROOT / "profiles" / "lvgl-ui" / ".clang-tidy"
            )
            tidy_cfg_text = tidy_cfg_file.read_text(encoding="utf-8")
            cc_dir = _find_compile_commands(project_root, cfg)
            cc_isystems = _extract_isystems_from_cc(cc_dir) if cc_dir else []
            extra_tidy_args = cfg.get("cpp", {}).get("extra_clang_tidy_args", []) or []

            for rel in source_files:
                abs_file = project_root / rel
                cmd = [clang_tidy_bin, f"--config={tidy_cfg_text}"]
                if cc_dir:
                    for inc in cc_isystems:
                        cmd.extend(["--extra-arg=-isystem", f"--extra-arg={inc}"])
                    for arg in extra_tidy_args:
                        cmd.append(f"--extra-arg={arg}")
                    cmd.extend(["-p", str(cc_dir), str(abs_file)])
                else:
                    cmd.append(str(abs_file))
                    cmd.append("--")
                    if abs_file.suffix.lower() == ".c":
                        cmd.append("-std=c11")
                    else:
                        cmd.append("-std=c++14")
                    if (project_root / "include").is_dir():
                        cmd.append(f"-I{project_root / 'include'}")
                    for inc in cfg.get("cpp", {}).get("extra_include_dirs", []):
                        inc_path = Path(inc) if Path(inc).is_absolute() else project_root / inc
                        if inc_path.is_dir():
                            cmd.append(f"-I{inc_path}")
                    cmd.extend(extra_tidy_args)

                proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
                for line in proc.stdout.splitlines():
                    m = CLANG_TIDY_RE.match(line.strip())
                    if not m:
                        continue
                    sev = m.group("sev")
                    if sev == "note":
                        continue
                    rule = m.group("rule") or "clang-tidy"
                    # Ignore missing third-party header parse errors when no compile_commands.json
                    if not cc_dir and rule == "clang-diagnostic-error" and "file not found" in m.group("msg"):
                        issues.append(Issue(
                            tool="clang-tidy",
                            severity="warning",
                            file=rel,
                            line=int(m.group("line")),
                            column=int(m.group("col")),
                            rule_id="MISSING_COMPILE_COMMANDS",
                            message=f"{m.group('msg')} (generate build/compile_commands.json for full analysis)",
                        ))
                        continue
                    try:
                        parsed_rel = str(Path(m.group("file")).resolve().relative_to(project_root.resolve()))
                    except ValueError:
                        parsed_rel = rel
                    issues.append(Issue(
                        tool="clang-tidy",
                        severity="error" if sev == "error" else "warning",
                        file=parsed_rel,
                        line=int(m.group("line")),
                        column=int(m.group("col")),
                        rule_id=rule,
                        message=m.group("msg").strip(),
                    ))

    return issues, skipped
