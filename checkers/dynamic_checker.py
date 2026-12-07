"""Dynamic memory checker using Valgrind (Memcheck) with XML report parsing."""

import shlex
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.config import PLATFORM_ROOT
from core.models import Issue


# Valgrind error kinds that always block (Error)
VALGRIND_ERROR_KINDS = {
    "InvalidRead",
    "InvalidWrite",
    "InvalidFree",
    "MismatchedFree",
    "InvalidJump",
    "Overlap",
    "SyscallParam",
    "UninitCondition",
    "UninitValue",
    "Leak_DefinitelyLost",
    "Leak_IndirectlyLost",
}


def run_valgrind_target(
    project_root: Path,
    cmd_str: str,
    timeout: int = 60,
    suppressions: Optional[str] = None,
    treat_still_reachable_as: str = "warning",
) -> Tuple[List[Issue], List[str]]:
    issues: List[Issue] = []
    skipped: List[str] = []

    vg = shutil.which("valgrind")
    if not vg:
        skipped.append("valgrind (not installed; run: sudo apt install -y valgrind)")
        return issues, skipped

    argv = shlex.split(cmd_str)
    if not argv:
        return issues, skipped

    # Resolve relative executable path against project_root
    exe = Path(argv[0])
    if not exe.is_absolute() and (project_root / exe).exists():
        argv[0] = str((project_root / exe).resolve())

    with tempfile.NamedTemporaryFile(prefix="qc_vg_", suffix=".xml", delete=False) as tf:
        xml_path = Path(tf.name)

    try:
        vg_cmd = [
            vg,
            "--tool=memcheck",
            "--leak-check=full",
            "--show-leak-kinds=all",
            "--track-origins=yes",
            "--xml=yes",
            f"--xml-file={xml_path}",
        ]
        # Attach default + project suppressions if present
        default_supp = PLATFORM_ROOT / "profiles" / "common" / "valgrind.supp"
        if default_supp.is_file():
            vg_cmd.append(f"--suppressions={default_supp}")
        if suppressions:
            sp = Path(suppressions)
            if not sp.is_absolute():
                sp = project_root / sp
            if sp.is_file():
                vg_cmd.append(f"--suppressions={sp}")

        vg_cmd.extend(argv)

        try:
            subprocess.run(
                vg_cmd,
                cwd=str(project_root),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            issues.append(Issue(
                tool="valgrind",
                severity="error",
                file=argv[0],
                line=0,
                rule_id="VALGRIND_TIMEOUT",
                message=f"Target timed out after {timeout}s under Valgrind: {cmd_str}",
                suggestion="Ensure GUI/event loop exits cleanly in test mode or increase timeout",
            ))
            return issues, skipped
        except OSError as exc:
            issues.append(Issue(
                tool="valgrind",
                severity="error",
                file=argv[0],
                line=0,
                rule_id="VALGRIND_EXEC_ERROR",
                message=f"Failed to execute target under Valgrind: {exc}",
            ))
            return issues, skipped

        if not xml_path.is_file() or xml_path.stat().st_size == 0:
            return issues, skipped

        try:
            tree = ET.parse(str(xml_path))
            root = tree.getroot()
        except ET.ParseError:
            return issues, skipped

        for err in root.findall("error"):
            kind = (err.findtext("kind") or "ValgrindError").strip()
            what = (err.findtext("what") or err.findtext("xwhat/text") or kind).strip()

            if kind in VALGRIND_ERROR_KINDS:
                sev = "error"
            elif kind in ("Leak_StillReachable", "Leak_PossiblyLost"):
                sev = "error" if treat_still_reachable_as == "error" else "warning"
            else:
                sev = "warning"

            # Find the first stack frame with source file & line (prefer project files)
            file_rel = Path(argv[0]).name
            line_no = 0
            func_name = ""
            frames = err.findall("stack/frame")
            chosen = None
            for fr in frames:
                f_dir = fr.findtext("dir")
                f_file = fr.findtext("file")
                f_line = fr.findtext("line")
                if f_file and f_line:
                    full_p = Path(f_dir) / f_file if f_dir else Path(f_file)
                    if chosen is None:
                        chosen = (full_p, int(f_line), fr.findtext("fn") or "")
                    try:
                        rel_try = full_p.resolve().relative_to(project_root.resolve())
                        chosen = (rel_try, int(f_line), fr.findtext("fn") or "")
                        break
                    except ValueError:
                        pass
            if chosen:
                file_rel = str(chosen[0])
                line_no = chosen[1]
                func_name = chosen[2]

            msg = f"{what}" + (f" (in {func_name})" if func_name else "")
            issues.append(Issue(
                tool="valgrind",
                severity=sev,
                file=file_rel,
                line=line_no,
                rule_id=kind,
                message=msg,
                suggestion="Check memory allocation/free lifecycle and pointer bounds",
            ))
    finally:
        if xml_path.exists():
            try:
                xml_path.unlink()
            except OSError:
                pass

    return issues, skipped


def check_valgrind(
    project_root: Path,
    cfg: Dict[str, Any],
    explicit_cmd: Optional[str] = None,
    explicit_timeout: Optional[int] = None,
    explicit_supp: Optional[str] = None,
) -> Tuple[List[Issue], List[str]]:
    vg_cfg = cfg.get("valgrind", {})
    supp = explicit_supp or vg_cfg.get("suppressions") or None
    still_sev = vg_cfg.get("treat_still_reachable_as", "warning")

    all_issues: List[Issue] = []
    all_skipped: List[str] = []

    if explicit_cmd:
        iss, skp = run_valgrind_target(
            project_root,
            explicit_cmd,
            timeout=explicit_timeout or 60,
            suppressions=supp,
            treat_still_reachable_as=still_sev,
        )
        return iss, skp

    targets = vg_cfg.get("targets", []) or []
    if not targets:
        all_skipped.append("valgrind (no targets configured in .quality.yaml; use --cmd or configure valgrind.targets)")
        return all_issues, all_skipped

    for tgt in targets:
        if isinstance(tgt, str):
            cmd_str = tgt
            timeout = 60
        else:
            cmd_str = tgt.get("cmd", "")
            timeout = int(tgt.get("timeout", 60))
        if not cmd_str:
            continue
        iss, skp = run_valgrind_target(
            project_root,
            cmd_str,
            timeout=timeout,
            suppressions=supp,
            treat_still_reachable_as=still_sev,
        )
        all_issues.extend(iss)
        all_skipped.extend(skp)

    return all_issues, all_skipped
