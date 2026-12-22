"""Cross-check the submitted Word tables against the PA4 and defect registers."""

import argparse
import csv
import re
import subprocess
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
REQUIRED = {
    f"TC-{i:03}"
    for lo, hi in [(1, 18), (21, 54), (62, 73), (77, 78), (80, 84)]
    for i in range(lo, hi + 1)
}


def register(name, prefix, size):
    with (HERE / name).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    expected = [f"{prefix}-{i:03}" for i in range(1, size + 1)]
    assert [r["ID"] for r in rows] == expected, name
    return {r["ID"]: r for r in rows}


def table_rows(table):
    for row in table.findall("{*}tr")[1:]:
        yield [
            " ".join(
                "".join(
                    " " if t.tag.endswith("}br") else t.text or ""
                    for t in p.iter()
                    if t.tag.endswith(("}t", "}br"))
                )
                for p in cell.findall(".//{*}p")
            ).strip()
            for cell in row.findall("{*}tc")
        ]


def check_junit(directory):
    names = set()
    for filename in ("pytest.xml", "playwright.xml"):
        items = list(ElementTree.parse(directory / filename).iter("testcase"))
        assert items, filename
        for item in items:
            name = item.attrib["name"]
            suite = item.attrib["classname"]
            assert not any(
                item.find(tag) is not None for tag in ("failure", "skipped", "error")
            ), name
            if filename == "pytest.xml":
                names.add(name.split("[", 1)[0])
                names.add(suite.split(".")[-1] + ".py")
            else:
                names.add(f"{suite} — {name}")
        print(f"{filename}: {len(items)} passed")
    for key, row in register("PA4.csv", "TC", 84).items():
        for ref in row["Evidence"].split(" | "):
            if ref.startswith("test_"):
                ref = ref.split(", ", 1)[0]
            elif ".spec.ts — " not in ref:
                continue
            assert ref in names, (key, ref)


def check():
    cases = register("PA4.csv", "TC", 84)
    defects = register("defects.csv", "DEF", 13)
    mapping = register("../requirements-traceability.csv", "FR", 49)
    assert Counter(r["Priority"] for r in mapping.values()) == {
        "Must": 38,
        "Should": 11,
    }
    for key, row in mapping.items():
        ids = set(row["Test cases"].split(", "))
        assert ids and ids <= cases.keys(), key
        assert row["Priority"] != "Must" or ids & REQUIRED, key

    with (HERE.parent / "release-traceability.csv").open(
        encoding="utf-8-sig"
    ) as stream:
        release = list(csv.DictReader(stream))
    index = {row["ID"]: row for row in release}
    assert len(index) == len(release)
    assert Counter(key.split("-")[0] for key in index) == {
        "FR": 49,
        "UC": 17,
        "AC": 106,
        "BR": 10,
        "NFR": 5,
    }
    for key, row in mapping.items():
        assert index[key]["Requirement or relation"] == row["Requirement"], key
    for i in range(1, 18):
        assert index[f"UC-{i:02}"]["Evidence"]
    if cases["TC-065"]["Status"] != "Pass":
        assert index["NFR-05"]["Status"] != "DONE", "Missing manual speech record"

    with zipfile.ZipFile(ROOT / "pa/PA5/T05-PA5.docx") as doc:
        tables = ElementTree.fromstring(doc.read("word/document.xml")).findall(
            ".//{*}tbl"
        )
    for level, *numbers in table_rows(tables[2]):
        counts = Counter(
            c["Status"] for c in cases.values() if level in ("Total", c["Level"])
        )
        passed, failed, blocked = (counts[k] for k in ("Pass", "Fail", "Blocked"))
        assert list(map(int, numbers)) == [
            sum(counts.values()),
            passed + failed,
            passed,
            failed,
            blocked,
        ], level
    for key, values in zip(cases, table_rows(tables[3]), strict=True):
        label, actual, status, links = values
        case = cases[key]
        assert label.split() == [key, case["Level"]], key
        assert case["Scope"] == (
            "Required / Must" if key in REQUIRED else "Optional / Should"
        ), key
        assert (
            actual == case["Actual"] and status == case["Status"] and case["Evidence"]
        ), key
        related = [d for d, r in defects.items() if key in r["Related PA4 cases"]]
        assert sorted(re.findall(r"DEF-\d+", links)) == related, key
    for key, values in zip(defects, table_rows(tables[4]), strict=True):
        defect = defects[key]
        ids = set(defect["Related PA4 cases"].split(", "))
        assert ids and ids <= cases.keys() and defect["Regression evidence"], key
        assert values[0] == key and set(re.findall(r"TC-\d+", values[5])) == ids, key
        assert values[2:5] == [
            defect[k] for k in ("Severity", "Priority", "Recorded status")
        ], key
        pr, merge = ("#125", "d1db237") if key == "DEF-013" else ("#118", "012ed9a")
        fixes = defect["Original fix commits"].split(", ")
        assert values[6].split() == [pr, *fixes], key
        for sha in fixes:
            command = ["git", "merge-base", "--is-ancestor", sha]
            subprocess.run([*command, merge], cwd=ROOT, check=True)
            assert subprocess.run([*command, merge + "^1"], cwd=ROOT).returncode == 1, (
                sha
            )
    print("49 FR mappings, 84 results and 13 defect links checked.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with Python assertions enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--junit", type=Path, help="Directory containing pytest.xml and playwright.xml"
    )
    args = parser.parse_args()
    if args.junit:
        check_junit(args.junit)
    check()
