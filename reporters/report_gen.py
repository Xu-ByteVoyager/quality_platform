"""Terminal, JSON, and HTML report generators."""

import datetime
import html
import json
import sys
from pathlib import Path
from typing import Dict

from core.models import CheckResult


USE_COLOR = sys.stdout.isatty()


def _c(code: str, text: str) -> str:
    if not USE_COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"


def print_terminal_report(result: CheckResult) -> None:
    print()
    print(_c("1;36", "=" * 72))
    print(_c("1;36", f"  Quality Gate Report  |  Project: {result.project_name}"))
    print(_c("1;36", "=" * 72))
    print(f"  Root    : {result.project_root}")
    print(f"  Profile : {result.profile}   |   Policy: fail_on={result.fail_on}")
    print(f"  Files   : {len(result.checked_files)} checked   |   Duration: {result.duration_sec:.2f}s")

    if result.skipped_tools:
        print(_c("33", "  Skipped : ") + "; ".join(sorted(set(result.skipped_tools))))

    print("-" * 72)

    if not result.issues:
        print(_c("1;32", "  No issues found. Clean code!"))
    else:
        # Sort errors first, then warnings, then file and line
        order = {"error": 0, "warning": 1, "info": 2}
        sorted_issues = sorted(
            result.issues,
            key=lambda x: (order.get(x.severity, 9), x.file, x.line),
        )
        for iss in sorted_issues:
            tag = (
                _c("1;31", "[ERROR]  ")
                if iss.severity == "error"
                else _c("1;33", "[WARNING]")
                if iss.severity == "warning"
                else _c("36", "[INFO]   ")
            )
            loc = f"{iss.file}:{iss.line}" if iss.line else iss.file
            rule = f" ({iss.rule_id})" if iss.rule_id else ""
            print(f"  {tag} [{iss.tool}] {loc}{rule}")
            print(f"           {iss.message}")
            if iss.suggestion:
                print(_c("90", f"           -> {iss.suggestion}"))

    print("-" * 72)
    err_str = _c("1;31" if result.error_count else "32", f"Errors: {result.error_count}")
    warn_str = _c("1;33" if result.warning_count else "32", f"Warnings: {result.warning_count}")
    verdict = _c("1;32", "PASSED") if result.passed else _c("1;31", "BLOCKED (FAILED)")
    print(f"  Summary : {err_str}  |  {warn_str}  |  Verdict: {verdict}")
    if result.report_html:
        print(f"  HTML    : {result.report_html}")
    if result.report_json:
        print(f"  JSON    : {result.report_json}")
    print(_c("1;36", "=" * 72))
    print()


def write_reports(result: CheckResult, report_dir: Path) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    json_path = report_dir / f"quality_report_{ts}.json"
    html_path = report_dir / f"quality_report_{ts}.html"
    latest_html = report_dir / "latest.html"

    result.report_json = str(json_path)
    result.report_html = str(html_path)

    with json_path.open("w", encoding="utf-8") as f:
        json.dump(result.to_dict(), f, indent=2, ensure_ascii=False)

    html_content = _render_html(result, ts)
    html_path.write_text(html_content, encoding="utf-8")
    latest_html.write_text(html_content, encoding="utf-8")


def _render_html(result: CheckResult, ts: str) -> str:
    rows = []
    order = {"error": 0, "warning": 1, "info": 2}
    for iss in sorted(result.issues, key=lambda x: (order.get(x.severity, 9), x.file, x.line)):
        badge = "badge-err" if iss.severity == "error" else "badge-warn"
        loc = f"{iss.file}:{iss.line}" if iss.line else iss.file
        sugg = f"<div class='sugg'>Suggestion: {html.escape(iss.suggestion)}</div>" if iss.suggestion else ""
        rows.append(
            f"<tr data-sev='{html.escape(iss.severity)}'>"
            f"<td><span class='badge {badge}'>{html.escape(iss.severity.upper())}</span></td>"
            f"<td><code>{html.escape(iss.tool)}</code></td>"
            f"<td><code>{html.escape(loc)}</code></td>"
            f"<td><code>{html.escape(iss.rule_id)}</code></td>"
            f"<td>{html.escape(iss.message)}{sugg}</td>"
            f"</tr>"
        )
    rows_html = "\n".join(rows) if rows else "<tr><td colspan='5' style='text-align:center;color:#2e7d32;'>No issues found!</td></tr>"
    status_cls = "pass" if result.passed else "fail"
    status_txt = "PASSED" if result.passed else "BLOCKED"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Quality Report - {html.escape(result.project_name)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 24px; background: #f5f7fa; color: #1f2937; }}
  .container {{ max-width: 1200px; margin: auto; background: #fff; padding: 24px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.06); }}
  h1 {{ margin-top: 0; font-size: 22px; display: flex; align-items: center; gap: 12px; }}
  .status {{ padding: 4px 12px; border-radius: 6px; font-size: 14px; font-weight: 700; color: #fff; }}
  .status.pass {{ background: #16a34a; }}
  .status.fail {{ background: #dc2626; }}
  .meta {{ color: #4b5563; font-size: 13px; margin-bottom: 18px; line-height: 1.6; }}
  .cards {{ display: flex; gap: 14px; margin-bottom: 20px; flex-wrap: wrap; }}
  .card {{ flex: 1; min-width: 150px; background: #f9fafb; border: 1px solid #e5e7eb; border-radius: 8px; padding: 14px; }}
  .card .num {{ font-size: 26px; font-weight: 700; }}
  .card.err .num {{ color: #dc2626; }}
  .card.warn .num {{ color: #d97706; }}
  .filters {{ margin-bottom: 12px; }}
  .filters button {{ padding: 6px 12px; margin-right: 6px; border: 1px solid #d1d5db; background: #fff; border-radius: 6px; cursor: pointer; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ padding: 10px 12px; border-bottom: 1px solid #e5e7eb; text-align: left; vertical-align: top; }}
  th {{ background: #f3f4f6; font-weight: 600; }}
  .badge {{ padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 700; color: #fff; }}
  .badge-err {{ background: #dc2626; }}
  .badge-warn {{ background: #d97706; }}
  .sugg {{ color: #6b7280; font-size: 12px; margin-top: 4px; }}
  code {{ background: #f3f4f6; padding: 1px 4px; border-radius: 3px; }}
</style>
</head>
<body>
<div class="container">
  <h1>Code Quality Report: {html.escape(result.project_name)} <span class="status {status_cls}">{status_txt}</span></h1>
  <div class="meta">
    <b>Project Root:</b> <code>{html.escape(result.project_root)}</code> |
    <b>Profile:</b> <code>{html.escape(result.profile)}</code> |
    <b>Policy:</b> <code>fail_on={html.escape(result.fail_on)}</code> |
    <b>Generated:</b> {ts}
  </div>
  <div class="cards">
    <div class="card err"><div>Errors (Blocking)</div><div class="num">{result.error_count}</div></div>
    <div class="card warn"><div>Warnings (Advisory)</div><div class="num">{result.warning_count}</div></div>
    <div class="card"><div>Files Checked</div><div class="num">{len(result.checked_files)}</div></div>
    <div class="card"><div>Duration</div><div class="num">{result.duration_sec:.2f}s</div></div>
  </div>
  <div class="filters">
    <button onclick="filterSev('all')">All</button>
    <button onclick="filterSev('error')">Errors Only</button>
    <button onclick="filterSev('warning')">Warnings Only</button>
  </div>
  <table>
    <thead><tr><th>Severity</th><th>Tool</th><th>Location</th><th>Rule</th><th>Message</th></tr></thead>
    <tbody id="issues-body">{rows_html}</tbody>
  </table>
</div>
<script>
function filterSev(sev) {{
  document.querySelectorAll('#issues-body tr').forEach(tr => {{
    tr.style.display = (sev === 'all' || tr.dataset.sev === sev) ? '' : 'none';
  }});
}}
</script>
</body>
</html>
"""
