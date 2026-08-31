"""Build a normalized SQLite database from CNKI statistical CSV files.

Reads every ``*.csv`` in ``data/external/raw/statistical-data-cnki/`` (the 105 annual
indicator files scraped from szjk.cnki.net) and loads them into
``data/processed/statistical-data-cnki.db``.

Source files are wide format: first two columns are ``指标名称(单位)`` and
``地区``, remaining columns are years (``2024年`` … ``2000年``). The builder
melts them into a long ``values`` table and normalises databases, indicators
and regions into their own tables. Indicator priority (P0/P1/P2/R) is joined
from ``ref/survey/cnki-database/COMPOSER-FIELDS-TO-USE.md``.

Schema (see ``data/processed/README.md`` for the full dictionary)::

    databases(id, name, dimension_id, frequency)
    indicators(id, db_id, name, unit, priority, n_years, n_regions, first_year, last_year)
    regions(id, name, level)            -- level ∈ {国家, 省, 市}
    obs_values(indicator_id, region_id, year, value)

Run:
    uv run python scripts/build-db-cnki.py            # build (default)
    uv run python scripts/build-db-cnki.py --verify   # run sanity queries
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

import pandas as pd

RAW_DIR = Path("data/external/raw/statistical-data-cnki")
DB_PATH = Path("data/processed/statistical-data-cnki.db")
REF_DIR = Path("ref/survey/cnki-database")
FIELD_REF = REF_DIR / "COMPOSER-FIELDS-TO-USE.md"

DATABASES = [
    ("01", "中国城市统计数据库",     "595b3bf46c0b44469ae0d38f531cd789", "year"),
    ("02", "中国县城统计数据库",     "b15573b2930f4154a299e6399926e6ea", "year"),
    ("03", "中国能源统计数据库",     "23f44ef9841e4806868e21b6189400c5", "year"),
    ("04", "中国城乡建设统计数据库", "fd70bbdbd51843a39a95f19a2782b9d", "year"),
    ("05", "中国人口普查数据库",     "4d1fbde3979a4b218f0b1693773d795d", "year"),
    ("06", "城市统计数据库（月度）", "e753e340d53e414687f9f04eabd79b7d", "month"),
]

# Region names that are aggregate levels, not cities.
NATIONAL_NAMES = {"中国"}
PROVINCE_NAMES = {
    "北京市", "天津市", "上海市", "重庆市",
    "河北省", "山西省", "辽宁省", "吉林省", "黑龙江省",
    "江苏省", "浙江省", "安徽省", "福建省", "江西省", "山东省",
    "河南省", "湖北省", "湖南省", "广东省", "海南省",
    "四川省", "贵州省", "云南省", "陕西省", "甘肃省", "青海省",
    "内蒙古自治区", "广西壮族自治区", "西藏自治区",
    "宁夏回族自治区", "新疆维吾尔自治区",
    "香港特别行政区", "澳门特别行政区", "台湾省",
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS databases (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    dimension_id  TEXT NOT NULL,
    frequency     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS indicators (
    id         INTEGER PRIMARY KEY,
    db_id     TEXT NOT NULL REFERENCES databases(id),
    name       TEXT NOT NULL,
    unit       TEXT,
    priority   TEXT,                       -- P0 / P1 / P2 / R / NULL
    n_years    INTEGER NOT NULL,
    n_regions  INTEGER NOT NULL,
    first_year INTEGER,
    last_year  INTEGER,
    UNIQUE(db_id, name, unit)
);
CREATE TABLE IF NOT EXISTS regions (
    id    INTEGER PRIMARY KEY,
    name  TEXT UNIQUE NOT NULL,
    level TEXT NOT NULL                    -- 国家 / 省 / 市
);
CREATE TABLE IF NOT EXISTS obs_values (
    indicator_id INTEGER NOT NULL REFERENCES indicators(id),
    region_id    INTEGER NOT NULL REFERENCES regions(id),
    year         INTEGER NOT NULL,
    value        REAL,
    PRIMARY KEY (indicator_id, region_id, year)
);
CREATE INDEX IF NOT EXISTS ix_values_year ON obs_values(year);
CREATE INDEX IF NOT EXISTS ix_values_region ON obs_values(region_id);
"""


def region_level(name: str) -> str:
    if name in NATIONAL_NAMES:
        return "国家"
    if name in PROVINCE_NAMES:
        return "省"
    return "市"


def parse_filename(stem: str) -> tuple[str, str, str]:
    """Split ``NN_指标名_单位`` into (db_code, indicator_name, unit).

    The filename uses underscores as separators (not parentheses), with the
    trailing segment being the unit. The indicator name may itself contain
    underscores (e.g. ``02_县城建设共管理与公共服务用地面积_平方公里``), so we
    cannot blindly split on the last underscore; instead we read the canonical
    name+unit from the CSV header after loading. Here we only extract the db
    code separately and return the in-file header as the source of truth.
    """
    m = re.match(r"^(\d{2})_(.+)$", stem)
    if not m:
        raise ValueError(f"unparseable filename: {stem}")
    db_code, rest = m.group(1), m.group(2)
    # Heuristic: trailing ``_unit`` segment. Unit segments rarely contain Chinese
    # chars like 指标/建设; this is a best-effort split corrected by the header.
    parts = rest.rsplit("_", 1)
    if len(parts) == 2:
        return db_code, parts[0], parts[1]
    return db_code, rest, ""


def parse_header_indicator(first_cell: str) -> tuple[str, str]:
    """Split ``指标名(单位)`` (the first CSV cell) into (name, unit)."""
    m = re.match(r"^(.+?)[（(]([^）)]+)[）)]$", first_cell.strip())
    if m:
        return m.group(1), m.group(2)
    return first_cell.strip(), ""


def load_priority_map() -> dict[tuple[str, str], str]:
    """Parse COMPOSER-FIELDS-TO-USE.md → {(indicator_name, unit): priority}.

    Table columns: 指标名 | 单位 | 优先级 | 用途 | 映射目标
    (The markdown ``|``-split yields a leading empty column, so indices are
    shifted by one. Priority is written in bold ``**P0**``.)
    """
    text = FIELD_REF.read_text(encoding="utf-8")
    out: dict[tuple[str, str], str] = {}
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cols = [c.strip() for c in line.split("|")]
        # ['', 指标名, 单位, 优先级, 用途, 映射目标, '']
        if len(cols) < 6:
            continue
        name = cols[1]
        unit = cols[2]
        pri = cols[3].strip("*")
        if not name or name.startswith("--") or name in {"指标名", "指标库"}:
            continue
        if pri not in {"P0", "P1", "P2", "R"}:
            continue
        out[(name, unit)] = pri
    return out


def year_columns(columns: list[str]) -> list[int]:
    """Extract integer years from header cells like ``2024年``."""
    years: list[int] = []
    for c in columns:
        m = re.match(r"^(\d{4})年$", c.strip())
        if m:
            years.append(int(m.group(1)))
    return years


def build() -> None:
    if not RAW_DIR.exists():
        sys.exit(f"raw dir not found: {RAW_DIR}")
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    pri_map = load_priority_map()
    files = sorted(RAW_DIR.glob("*.csv"))
    print(f"found {len(files)} CSV files")

    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA_SQL)
    conn.executemany(
        "INSERT INTO databases(id, name, dimension_id, frequency) VALUES (?,?,?,?)",
        DATABASES,
    )

    region_cache: dict[str, int] = {}
    indicator_cache: dict[tuple[str, str, str], int] = {}
    n_files = n_rows = n_cells = 0
    pri_hit = 0

    for f in files:
        db_code, _, _ = parse_filename(f.stem)  # db_code only; header is authoritative

        df = pd.read_csv(f, encoding="utf-8-sig")
        if df.empty or len(df.columns) < 3:
            continue
        # The CSV header cell of column 0 is the generic label
        # ``指标名称(单位)``; the actual indicator name (``指标名(单位)``) is
        # repeated verbatim in every row of column 0, so read it from the first
        # data cell.
        ind_name, unit = parse_header_indicator(str(df.iloc[0, 0]))
        if not ind_name:
            continue
        priority = pri_map.get((ind_name, unit))
        if priority:
            pri_hit += 1

        years = year_columns(list(df.columns[2:]))
        if not years:
            continue

        # Melt wide → long.
        id_cols = df.columns[:2].tolist()
        value_cols = df.columns[2:].tolist()
        long = df.melt(
            id_vars=id_cols, value_vars=value_cols,
            var_name="year_label", value_name="value",
        )
        long["year"] = long["year_label"].astype(str).str.extract(r"(\d{4})").astype(int)
        long["value"] = pd.to_numeric(long["value"], errors="coerce")
        long = long.dropna(subset=["year"])
        long["region"] = long[id_cols[1]].astype(str).str.strip()

        # Upsert regions.
        for reg in long["region"].unique():
            if reg not in region_cache:
                rid = conn.execute(
                    "INSERT INTO regions(name, level) VALUES (?,?)",
                    (reg, region_level(reg)),
                ).lastrowid
                region_cache[reg] = rid

        # Upsert indicator.
        key = (db_code, ind_name, unit)
        valid = long.dropna(subset=["value"])
        if key not in indicator_cache:
            iid = conn.execute(
                "INSERT INTO indicators"
                "(db_id, name, unit, priority, n_years, n_regions, first_year, last_year)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (
                    db_code, ind_name, unit, priority,
                    int(valid["year"].nunique()) if len(valid) else 0,
                    int(long["region"].nunique()),
                    int(valid["year"].min()) if len(valid) else None,
                    int(valid["year"].max()) if len(valid) else None,
                ),
            ).lastrowid
            indicator_cache[key] = iid
        iid = indicator_cache[key]

        rows = [
            (iid, region_cache[r], int(y), (float(v) if pd.notna(v) else None))
            for r, y, v in zip(long["region"], long["year"], long["value"])
        ]
        conn.executemany(
            "INSERT OR REPLACE INTO obs_values(indicator_id, region_id, year, value)"
            " VALUES (?,?,?,?)",
            rows,
        )

        n_files += 1
        n_rows += len(rows)
        n_cells += int(long["value"].notna().sum())

    # Refresh indicator stats from actual stored values (more accurate than the
    # per-file estimate above, which only saw one file at a time).
    conn.execute("""
        UPDATE indicators SET
            n_years   = (SELECT COUNT(DISTINCT year) FROM obs_values
                         WHERE indicator_id = indicators.id),
            n_regions = (SELECT COUNT(DISTINCT region_id) FROM obs_values
                         WHERE indicator_id = indicators.id),
            first_year = (SELECT MIN(year) FROM obs_values
                          WHERE indicator_id = indicators.id),
            last_year  = (SELECT MAX(year) FROM obs_values
                          WHERE indicator_id = indicators.id)
    """)

    conn.commit()

    # Summary.
    stats = {
        "files_loaded": n_files,
        "indicator_count": conn.execute("SELECT COUNT(*) FROM indicators").fetchone()[0],
        "region_count": conn.execute("SELECT COUNT(*) FROM regions").fetchone()[0],
        "value_rows": conn.execute("SELECT COUNT(*) FROM obs_values").fetchone()[0],
        "non_null_values": conn.execute(
            "SELECT COUNT(*) FROM obs_values WHERE value IS NOT NULL"
        ).fetchone()[0],
        "priority_matched": pri_hit,
    }
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    # Useful helper views.
    conn.executescript("""
        CREATE VIEW IF NOT EXISTS v_coverage AS
        SELECT i.id, i.db_id, i.name, i.unit, i.priority,
               i.n_regions, i.n_years, i.first_year, i.last_year
          FROM indicators i
         ORDER BY i.db_id, i.priority, i.name;
        CREATE VIEW IF NOT EXISTS v_values AS
        SELECT d.id AS db_id, d.name AS db_name,
               i.id AS indicator_id, i.name AS indicator,
               i.unit, i.priority,
               r.id AS region_id, r.name AS region, r.level AS region_level,
               v.year, v.value
          FROM obs_values v
          JOIN indicators i ON i.id = v.indicator_id
          JOIN regions r    ON r.id = v.region_id
          JOIN databases d  ON d.id = i.db_id;
    """)
    conn.close()

    # Compact to reclaim space from the delete-heavy build.
    tmp = sqlite3.connect(DB_PATH)
    tmp.execute("VACUUM")
    tmp.close()
    size_kb = DB_PATH.stat().st_size // 1024
    print(f"wrote {DB_PATH} ({size_kb} KB)")


def verify() -> None:
    conn = sqlite3.connect(DB_PATH)
    print("\n=== per-database indicator counts ===")
    for row in conn.execute(
        "SELECT d.id, d.name, COUNT(i.id)"
        " FROM databases d LEFT JOIN indicators i ON i.db_id = d.id"
        " GROUP BY d.id ORDER BY d.id"
    ):
        print(f"  {row[0]}  {row[1]:<20s} {row[2]} indicators")

    print("\n=== priority distribution ===")
    for row in conn.execute(
        "SELECT COALESCE(priority, '(none)') AS p, COUNT(*)"
        " FROM indicators GROUP BY p ORDER BY p"
    ):
        print(f"  {row[0]:<6s} {row[1]}")

    print("\n=== region level distribution ===")
    for row in conn.execute(
        "SELECT level, COUNT(*) FROM regions GROUP BY level ORDER BY level"
    ):
        print(f"  {row[0]:<4s} {row[1]}")

    print("\n=== sample: 城市集中供热面积 for 郑州市 ===")
    for row in conn.execute(
        "SELECT v.year, v.value"
        " FROM obs_values v"
        " JOIN indicators i ON i.id = v.indicator_id"
        " JOIN regions r ON r.id = v.region_id"
        " WHERE i.name = '城市集中供热面积' AND r.name = '郑州市'"
        " ORDER BY v.year DESC LIMIT 5"
    ):
        print(f"  {row[0]}  {row[1]}")

    print("\n=== sample: 城市建成区面积 across 01 vs 04 for 郑州市 ===")
    for row in conn.execute(
        "SELECT d.id, v.year, v.value"
        " FROM obs_values v"
        " JOIN indicators i ON i.id = v.indicator_id"
        " JOIN regions r ON r.id = v.region_id"
        " JOIN databases d ON d.id = i.db_id"
        " WHERE i.name = '城市建成区面积' AND r.name = '郑州市'"
        " ORDER BY d.id, v.year DESC LIMIT 6"
    ):
        print(f"  db={row[0]}  {row[1]}  {row[2]}")
    conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Build CNKI statistical SQLite DB.")
    ap.add_argument("--verify", action="store_true", help="run sanity queries")
    args = ap.parse_args()
    if args.verify:
        verify()
    else:
        build()
