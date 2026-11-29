"""The result table: rows of (status, check, detail), printed as a table or written as JSON."""
from __future__ import annotations

import shutil
import textwrap
from dataclasses import asdict, dataclass

PASS, WARN, FAIL, INFO = "PASS", "WARN", "FAIL", "INFO"
STATUSES = (FAIL, WARN, PASS, INFO)


@dataclass
class Row:
    status: str
    check: str
    detail: str
    section: str


class Report:
    def __init__(self):
        self.rows: list = []
        self.section = ""

    def add(self, status: str, check: str, detail: str) -> None:
        if status not in STATUSES:
            raise ValueError("unknown status %r" % status)
        self.rows.append(Row(status, check, detail, self.section))

    def count(self, status: str) -> int:
        return sum(1 for row in self.rows if row.status == status)

    @property
    def failed(self) -> bool:
        return self.count(FAIL) > 0

    def summary(self) -> str:
        failed, warned, passed, info = (self.count(s) for s in (FAIL, WARN, PASS, INFO))
        return "RESULT: %s (%d failed, %d warning%s, %d passed, %d info)" % (
            FAIL if failed else PASS, failed, warned, "" if warned == 1 else "s", passed, info)

    def table(self, width: int | None = None) -> str:
        if not self.rows:
            return "(no checks ran)"
        if width is None:
            width = shutil.get_terminal_size((120, 24)).columns - 1
        width = max(width, 80)
        check_width = min(max(len(row.check) for row in self.rows), 36)
        detail_width = max(width - 6 - 2 - check_width - 2, 30)
        out = ["%-6s  %-*s  %s" % ("STATUS", check_width, "CHECK", "DETAIL")]
        for row in self.rows:
            checks = textwrap.wrap(row.check, check_width, break_long_words=True) or [""]
            details = textwrap.wrap(row.detail, detail_width, break_long_words=False, break_on_hyphens=False) or [""]
            for k in range(max(len(checks), len(details))):
                status = row.status if k == 0 else ""
                check = checks[k] if k < len(checks) else ""
                detail = details[k] if k < len(details) else ""
                out.append(("%-6s  %-*s  %s" % (status, check_width, check, detail)).rstrip())
        return "\n".join(out)

    def to_dict(self) -> dict:
        return {
            "result": FAIL if self.failed else PASS,
            "counts": {s.lower(): self.count(s) for s in STATUSES},
            "rows": [asdict(row) for row in self.rows],
        }
