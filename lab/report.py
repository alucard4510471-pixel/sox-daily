"""Write each study as Markdown and keep a searchable CSV ledger."""
import csv
import datetime
import os

from lab.data import ROOT

COLUMNS = ["date", "slug", "question", "condition", "n", "key_stat",
           "baseline", "robust", "label", "file"]
_LEDGER_KEYS = COLUMNS[2:-1]


def _cell(value):
    if value is None:
        return "—"
    return str(value).replace("|", "\\|")


def table(headers, rows):
    lines = ["| " + " | ".join(_cell(h) for h in headers) + " |",
             "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def _read_ledger(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_study(slug, title, sections, ledger, root=ROOT):
    unknown = set(ledger) - set(_LEDGER_KEYS)
    if unknown:
        raise ValueError("unknown ledger keys: " + ", ".join(sorted(unknown)))
    today = datetime.date.today()
    rel = "studies/%s_%s.md" % (today.strftime("%Y%m%d"), slug)
    md_path = os.path.abspath(os.path.join(root, *rel.split("/")))
    os.makedirs(os.path.dirname(md_path), exist_ok=True)
    body = "# %s\n\n" % title + "".join(
        "## %s\n\n%s\n\n" % (h, b) for h, b in sections)
    with open(md_path, "w", encoding="utf-8", newline="") as f:
        f.write(body)

    row = {"date": today.isoformat(), "slug": slug, "file": rel}
    for k in _LEDGER_KEYS:
        v = ledger.get(k, "")
        row[k] = "" if v is None else v
    ledger_path = os.path.join(root, "台帳.csv")
    rows = [r for r in _read_ledger(ledger_path)
            if not (r["date"] == row["date"] and r["slug"] == slug)]
    rows.append(row)
    with open(ledger_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return md_path


def find(keyword, root=ROOT):
    return [r for r in _read_ledger(os.path.join(root, "台帳.csv"))
            if keyword in r["question"] or keyword in r["condition"]]
