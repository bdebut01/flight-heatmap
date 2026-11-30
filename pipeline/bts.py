"""Shared pieces of the data pipeline: BTS file reading, the airport table and the monthly ledgers.

A ledger (pipeline/months/YYYY-MM.json) is one month of scheduled passenger departures from US
airports, already credited to the selling brand: [origin id, destination id, brand, departures]
rows plus what the build needs to know about each carrier. Ledgers are small and committed, so
a month is downloaded from BTS once and never again.
"""
import csv, io, json, re, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MONTHS_DIR = ROOT / 'months'
REF_DIR = ROOT / 'ref'
AIRPORTS = REF_DIR / 'airports.csv'
ATLAS = REF_DIR / 'us-atlas-states-10m.json'
AIRPORT_COLS = ['AIRPORT_ID', 'AIRPORT', 'DISPLAY_AIRPORT_NAME', 'DISPLAY_AIRPORT_CITY_NAME_FULL',
                'DISPLAY_CITY_MARKET_NAME_FULL', 'AIRPORT_STATE_CODE', 'AIRPORT_COUNTRY_CODE_ISO', 'LATITUDE', 'LONGITUDE']

PACIFIC = {'GU', 'MP', 'AS', 'TT'}      # Guam, N. Marianas, American Samoa, Trust Territory: left off
MERGE = {'HA': 'AS'}                     # Hawaiian reports under Alaska from 2026

YM = re.compile(r'^\d{4}-\d{2}$')

def open_csv(path, member=None):
    """Yield dict rows from a CSV, or from the (first / named) CSV inside a zip."""
    path = Path(path)
    if path.suffix == '.zip':
        z = zipfile.ZipFile(path)
        name = member or next(n for n in z.namelist() if n.lower().endswith('.csv') and 'documentation' not in n.lower())
        with z.open(name) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, encoding='utf-8-sig', newline=''))
    else:
        with open(path, encoding='utf-8-sig', newline='') as f:
            yield from csv.DictReader(f)

def month_index(ym):
    return int(ym[:4]) * 12 + int(ym[5:]) - 1

def month_of(i):
    return f'{i // 12}-{i % 12 + 1:02d}'

# ---------------------------------------------------------------- airports
def load_airports():
    """BTS airport id -> row of AIRPORT_COLS (current record only)."""
    return {r['AIRPORT_ID']: r for r in open_csv(AIRPORTS)}

def write_airports(master_coordinate):
    """Trim the BTS Master Coordinate download to the columns and records the pipeline uses."""
    rows = sorted((r for r in open_csv(master_coordinate) if r['AIRPORT_IS_LATEST'] == '1'), key=lambda r: int(r['AIRPORT_ID']))
    with open(AIRPORTS, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n'); w.writerow(AIRPORT_COLS)
        for r in rows:
            w.writerow([r[c] for c in AIRPORT_COLS])
    return len(rows)

# ---------------------------------------------------------------- ledgers
def ledger_path(ym):
    return MONTHS_DIR / f'{ym}.json'

def ledger_months():
    return sorted(p.stem for p in MONTHS_DIR.glob('*.json') if YM.match(p.stem))

def write_ledger(ym, flights, carriers):
    """flights: {(origin id, dest id, brand): departures}; carriers: {code: {'n', 'foreign', 'group'}}.
    One row per line and sorted, so a rebuilt month diffs cleanly."""
    MONTHS_DIR.mkdir(exist_ok=True)
    num = lambda v: int(v) if v == int(v) else round(v, 4)
    rows = sorted((int(o), int(d), b, num(v)) for (o, d, b), v in flights.items() if v > 0)
    lines = [f'{{"month":"{ym}","carriers":{json.dumps(dict(sorted(carriers.items())), ensure_ascii=False, separators=(",", ":"))},"flights":[']
    lines += [json.dumps(list(r), ensure_ascii=False, separators=(',', ':')) + ',' for r in rows]
    if rows:
        lines[-1] = lines[-1][:-1]
    lines.append(']}')
    ledger_path(ym).write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return len(rows)

def read_ledger(ym):
    return json.loads(ledger_path(ym).read_text(encoding='utf-8'))
