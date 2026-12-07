"""Engineering hygiene checker: conflict markers, CRLF, large files, secrets."""

import re
from pathlib import Path
from typing import Any, Dict, List

from core.models import Issue


CONFLICT_RE = re.compile(r"^(<{7}\s|={7}$|>{7}\s)")

SECRET_PATTERNS = [
    ("HARDCODED_PRIVATE_KEY", re.compile(r"-----BEGIN (RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----")),
    ("HARDCODED_AWS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("HARDCODED_SECRET", re.compile(r"""(?i)\b(api[_-]?key|secret[_-]?key|access[_-]?token|password|passwd)\s*[:=]\s*["'][A-Za-z0-9_\-/@$!%*#?&]{8,}["']""")),
]

TEXT_EXTENSIONS = {
    ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hh",
    ".py", ".sh", ".bash", ".cmake", ".txt", ".md",
    ".yaml", ".yml", ".json", ".dts", ".dtsi", ".bb", ".bbappend",
    ".conf", ".mk", ".in",
}


def _is_probably_text(fpath: Path) -> bool:
    if fpath.suffix.lower() in TEXT_EXTENSIONS or fpath.name in ("Makefile", "Kconfig", "CMakeLists.txt"):
        return True
    try:
        chunk = fpath.read_bytes()[:1024]
        return b"\x00" not in chunk
    except OSError:
        return False


def check_hygiene(project_root: Path, rel_files: List[str], cfg: Dict[str, Any]) -> List[Issue]:
    issues: List[Issue] = []
    hcfg = cfg.get("hygiene", {})
    max_mb = float(hcfg.get("max_file_size_mb", 5))
    check_crlf = bool(hcfg.get("check_crlf", True))
    check_secrets = bool(hcfg.get("check_secrets", True))
    check_conflicts = bool(hcfg.get("check_conflict_markers", True))

    for rel in rel_files:
        fpath = project_root / rel
        if not fpath.is_file():
            continue

        # 1. Large file check
        size_mb = fpath.stat().st_size / (1024.0 * 1024.0)
        if size_mb > max_mb:
            issues.append(Issue(
                tool="hygiene",
                severity="error",
                file=rel,
                line=0,
                rule_id="LARGE_FILE",
                message=f"File size {size_mb:.2f} MB exceeds limit ({max_mb:.1f} MB)",
                suggestion="Remove build artifacts/binaries from git or add to .gitignore / Git LFS",
            ))
            continue

        if not _is_probably_text(fpath):
            continue

        try:
            raw = fpath.read_bytes()
        except OSError:
            continue

        # 2. CRLF check (Warning)
        if check_crlf and b"\r\n" in raw:
            issues.append(Issue(
                tool="hygiene",
                severity="warning",
                file=rel,
                line=1,
                rule_id="CRLF_LINE_ENDINGS",
                message="File contains Windows CRLF (\\r\\n) line endings",
                suggestion="Convert to Unix LF line endings (dos2unix or editor setting)",
            ))

        text = raw.decode("utf-8", errors="ignore")
        for idx, line in enumerate(text.splitlines(), start=1):
            # 3. Git merge conflict markers (Error)
            if check_conflicts and CONFLICT_RE.match(line):
                issues.append(Issue(
                    tool="hygiene",
                    severity="error",
                    file=rel,
                    line=idx,
                    rule_id="MERGE_CONFLICT_MARKER",
                    message=f"Unresolved Git merge conflict marker: {line[:20]}",
                    suggestion="Resolve merge conflict before committing",
                ))

            # 4. Hardcoded secrets (Error)
            if check_secrets:
                for rule_id, pat in SECRET_PATTERNS:
                    if pat.search(line):
                        # Ignore obvious placeholders
                        lower = line.lower()
                        if any(tok in lower for tok in ("example", "placeholder", "your_", "dummy", "changeme", "xxx")):
                            continue
                        issues.append(Issue(
                            tool="hygiene",
                            severity="error",
                            file=rel,
                            line=idx,
                            rule_id=rule_id,
                            message="Potential hardcoded secret or credential detected",
                            suggestion="Move secrets to environment variables or secure vault",
                        ))
                        break

    return issues
