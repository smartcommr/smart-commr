"""
Vendor eHA's Master List of Settlements (MLoS) into the geo seed fixture.

    python scripts/vendor_mlos.py ~/Downloads/mlos.v13.1.xlsx

Writes `modules/refdata/fixtures/nigeria_mlos_settlements.csv.gz`: one row per
settlement, trimmed to what `seed_geo` loads (state, LGA, ward + its eHA code,
settlement + its MLoS id), sorted so a new MLoS version diffs as cleanly as a
gzip can. Rows the MLoS itself flags `duplicate_check` are dropped.

Run it when eHA publishes a new MLoS version, then `python manage.py seed_geo`.
Needs openpyxl (already a platform dependency).
"""

import csv
import gzip
import io
import sys
from pathlib import Path

import openpyxl

OUT = Path(__file__).resolve().parents[1] / "modules" / "refdata" / "fixtures" / "nigeria_mlos_settlements.csv.gz"
COLUMNS = ["mlos_id", "state_name", "lga_name", "ward_name", "ward_code", "settlement_name"]


def main(source: str) -> None:
    sheet = openpyxl.load_workbook(source, read_only=True, data_only=True).worksheets[0]
    rows = sheet.iter_rows(values_only=True)
    header = [str(h) for h in next(rows)]
    at = {name: header.index(name) for name in ("id", "duplicate_check", "state_name", "lga_name", "ward_name", "ward_code", "settlement_name")}
    out, dropped = [], 0
    for row in rows:
        if row[at["duplicate_check"]] in (True, "TRUE", "True", 1):
            dropped += 1
            continue
        cells = [row[at[k]] for k in ("id", "state_name", "lga_name", "ward_name", "ward_code", "settlement_name")]
        if any(c in (None, "") for c in cells):
            dropped += 1
            continue
        out.append([str(int(cells[0]))] + [str(c).strip() for c in cells[1:]])
    out.sort(key=lambda r: (r[1], r[2], r[4], r[5].lower(), int(r[0])))
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows(out)
    # mtime=0 keeps the gzip byte-identical for identical content.
    with gzip.GzipFile(OUT, "wb", mtime=0) as handle:
        handle.write(buffer.getvalue().encode("utf-8"))
    print(f"{len(out)} settlements → {OUT} ({OUT.stat().st_size // 1024} KB); {dropped} rows dropped")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
