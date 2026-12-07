"""PetaLinux / Linux Kernel Driver checker: checkpatch.pl, cppcheck (kernel), sparse."""

import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Tuple

from core.config import PLATFORM_ROOT
from core.models import Issue


DRIVER_EXTS = {".c", ".h"}

CHECKPATCH_RE = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):\s+(?P<sev>ERROR|WARNING|CHECK):\s*(?:(?P<rule>[A-Z0-9_]+):\s+)?(?P<msg>.+)$"
)

SPARSE_RE = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):(?P<col>\d+):\s+(?P<sev>error|warning):\s+(?P<msg>.+)$"
)


def _load_checkpatch_flags(cfg: Dict[str, Any]) -> List[str]:
    conf = PLATFORM_ROOT / "profiles" / "petalinux-driver" / "checkpatch.conf"
    flags: List[str] = []
    if conf.is_file():
        for raw in conf.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#"):
                flags.append(line)
    extra = cfg.get("petalinux", {}).get("checkpatch_extra_args", []) or []
    flags.extend(extra)
    return flags


def check_petalinux_driver(
    project_root: Path,
    rel_files: List[str],
    cfg: Dict[str, Any],
) -> Tuple[List[Issue], List[str]]:
    issues: List[Issue] = []
    skipped: List[str] = []

    target_files = [f for f in rel_files if Path(f).suffix.lower() in DRIVER_EXTS]
    if not target_files:
        return issues, skipped

    # 1. Linux official checkpatch.pl
    checkpatch = PLATFORM_ROOT / "vendor" / "checkpatch.pl"
    perl = shutil.which("perl")
    if not checkpatch.is_file() or not perl:
        skipped.append("checkpatch.pl (missing vendor/checkpatch.pl or perl)")
    else:
        flags = _load_checkpatch_flags(cfg)
        for rel in target_files:
            abs_file = project_root / rel
            if not abs_file.is_file():
                continue
            cmd = [perl, str(checkpatch)] + flags + ["-f", str(abs_file)]
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
            for line in proc.stdout.splitlines():
                m = CHECKPATCH_RE.match(line.strip())
                if not m:
                    continue
                raw_sev = m.group("sev")
                sev = "error" if raw_sev == "ERROR" else "warning"
                rule = m.group("rule") or "CHECKPATCH"
                issues.append(Issue(
                    tool="checkpatch",
                    severity=sev,
                    file=rel,
                    line=int(m.group("line")),
                    rule_id=rule,
                    message=m.group("msg").strip(),
                ))

    # 2. cppcheck (kernel-safe profile)
    cppcheck_bin = shutil.which("cppcheck")
    if not cppcheck_bin:
        skipped.append("cppcheck (not installed)")
    else:
        supp_file = PLATFORM_ROOT / "profiles" / "petalinux-driver" / "cppcheck-suppressions.txt"
        cmd = [
            cppcheck_bin,
            "--enable=warning,style,performance,portability",
            "--inline-suppr",
            "--xml",
            "--xml-version=2",
            f"--suppressions-list={supp_file}",
            "-D__KERNEL__",
            "-D__user=",
            "-D__iomem=",
            "-D__init=",
            "-D__exit=",
            "-D__force=",
            "-D__must_check=",
            "-D__percpu=",
            "-D__rcu=",
        ]
        cmd.extend(str(project_root / f) for f in target_files)
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        xml_out = proc.stderr.strip()
        if xml_out:
            try:
                root = ET.fromstring(xml_out)
                for err in root.findall(".//error"):
                    err_id = err.attrib.get("id", "cppcheck")
                    if err_id in ("missingIncludeSystem", "missingInclude", "unmatchedSuppression", "unknownMacro", "toomanyconfigs"):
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
                        rel = target_files[0]
                        line_no, col_no = 0, 0
                    issues.append(Issue(
                        tool="cppcheck-kernel",
                        severity=sev,
                        file=rel,
                        line=line_no,
                        column=col_no,
                        rule_id=err_id,
                        message=msg,
                    ))
            except ET.ParseError:
                pass

    # 3. sparse (optional: requires sparse binary + configured PetaLinux kernel_dir + Makefile)
    sparse_bin = shutil.which("sparse")
    peta_cfg = cfg.get("petalinux", {})
    kernel_dir = peta_cfg.get("kernel_dir", "").strip()
    if not sparse_bin:
        skipped.append("sparse (not installed; run: sudo apt install -y sparse)")
    elif not kernel_dir or not Path(kernel_dir).is_dir():
        skipped.append("sparse (petalinux.kernel_dir not configured in .quality.yaml)")
    else:
        # Find unique module directories containing a Makefile
        mod_dirs = set()
        for rel in target_files:
            parent = (project_root / rel).parent
            if (parent / "Makefile").is_file():
                mod_dirs.add(parent)
        for mod_dir in sorted(mod_dirs):
            cmd = [
                "make",
                "-C", kernel_dir,
                f"M={mod_dir}",
                f"ARCH={peta_cfg.get('arch', 'arm64')}",
                f"CROSS_COMPILE={peta_cfg.get('cross_compile', 'aarch64-linux-gnu-')}",
                "C=1",
                "modules",
            ]
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
            combined = proc.stdout + "\n" + proc.stderr
            for line in combined.splitlines():
                m = SPARSE_RE.match(line.strip())
                if not m:
                    continue
                try:
                    rel = str(Path(m.group("file")).resolve().relative_to(project_root.resolve()))
                except ValueError:
                    rel = m.group("file")
                issues.append(Issue(
                    tool="sparse",
                    severity="error" if m.group("sev") == "error" else "warning",
                    file=rel,
                    line=int(m.group("line")),
                    column=int(m.group("col")),
                    rule_id="SPARSE",
                    message=m.group("msg").strip(),
                ))

    return issues, skipped
