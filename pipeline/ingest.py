"""Turn raw BTS downloads into monthly ledgers (pipeline/months/YYYY-MM.json).

For each month: T-100 Segment departures from US airports (scheduled passenger service), with
regional flights credited to the brand that sold them using that month's Marketing Carrier
On-Time file. A month without its on-time file is skipped, so it never borrows another month's shares.

  python3 pipeline/ingest.py [--raw data/raw] [--months 2026-07,2026-08] [--redo] [--airports]

By default it writes every month the T-100 files hold that has an on-time file and no ledger yet.
--airports refreshes pipeline/ref/airports.csv from the Master Coordinate zip in --raw first.
"""
import argparse, collections, re, sys
from pathlib import Path
from bts import MERGE, PACIFIC, YM, ledger_months, load_airports, open_csv, write_airports, write_ledger

def otp_file(raw, ym):
    p = raw / f'otp_mkt_{ym[:4]}_{ym[5:]}.zip'
    return p if p.exists() else None

def regional_shares(path):
    """Shares of each regional operator's flights by the brand that sold them, per route and
    per operator overall (fallback for routes the file lacks)."""
    route = collections.defaultdict(collections.Counter)
    carrier = collections.defaultdict(collections.Counter)
    for r in open_csv(path):
        if r['Cancelled'].startswith('1'):
            continue
        op = (r.get('Operating_Airline ') or r.get('Operating_Airline') or '').strip()
        mk = r['Marketing_Airline_Network'].strip()
        if op and mk and op != mk:
            route[(op, r['Origin'], r['Dest'])][mk] += 1
            carrier[op][mk] += 1
    norm = lambda c: {k: v / sum(c.values()) for k, v in c.items()}
    return {k: norm(v) for k, v in route.items()}, {k: norm(v) for k, v in carrier.items()}

def t100_months(raw):
    """Months each T-100 year file holds, read from the file itself."""
    out = {}
    for path in sorted(raw.glob('t100_segment_all_*.zip')):
        for r in open_csv(path):
            out.setdefault(f"{r['YEAR']}-{int(r['MONTH']):02d}", path)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--raw', default='data/raw')
    ap.add_argument('--months', default='', help='comma or space separated YYYY-MM; default: every new month')
    ap.add_argument('--redo', action='store_true', help='rewrite months that already have a ledger')
    ap.add_argument('--airports', action='store_true', help='refresh pipeline/ref/airports.csv from the Master Coordinate zip')
    a = ap.parse_args(); raw = Path(a.raw)

    if a.airports:
        src = next(iter(sorted(raw.glob('bts_master_coordinate*.zip'))), None)
        if not src:
            sys.exit(f'no bts_master_coordinate*.zip in {raw}')
        print(f'  airports.csv: {write_airports(src)} airports', file=sys.stderr)

    held = t100_months(raw)
    if a.months:
        want = [m for m in re.split(r'[,\s]+', a.months.strip()) if m]
        bad = [m for m in want if not YM.match(m) or m not in held]
        if bad:
            sys.exit(f'not in the T-100 files in {raw}: {", ".join(bad)}')
    else:
        have = set(ledger_months())
        want = [m for m in sorted(held) if a.redo or m not in have]
    ready = [m for m in want if otp_file(raw, m)]
    for m in want:
        if m not in ready:
            print(f'  WARNING {m}: no on-time file (otp_mkt_{m[:4]}_{m[5:]}.zip), month skipped', file=sys.stderr)
    if not ready:
        print('  nothing to ingest', file=sys.stderr)
        return

    mc = load_airports()
    shares = {}
    for m in ready:
        shares[m] = regional_shares(otp_file(raw, m))
        print(f'  regional shares {m}: {len(shares[m][1])} operators', file=sys.stderr)

    flights = {m: collections.defaultdict(float) for m in ready}
    carriers = {m: collections.defaultdict(dict) for m in ready}
    unknown = collections.Counter()
    for path in sorted({held[m] for m in ready}):
        for r in open_csv(path):
            ym = f"{r['YEAR']}-{int(r['MONTH']):02d}"
            if ym not in flights:
                continue
            # scheduled passenger service from US airports (class F with seats; zero seats = cargo-only)
            if r['CLASS'] != 'F' or r['ORIGIN_COUNTRY'] != 'US' or float(r['SEATS'] or 0) == 0:
                continue
            o, d = mc.get(r['ORIGIN_AIRPORT_ID']), mc.get(r['DEST_AIRPORT_ID'])
            dep = float(r['DEPARTURES_PERFORMED'] or 0)
            if o is None or d is None:
                unknown[ym] += dep
                continue
            if o['AIRPORT_STATE_CODE'] in PACIFIC or d['AIRPORT_STATE_CODE'] in PACIFIC:
                continue
            raw_c = r['UNIQUE_CARRIER']; c = MERGE.get(raw_c, raw_c); info = carriers[ym]
            info[raw_c].setdefault('n', r['UNIQUE_CARRIER_NAME'])
            if r['DATA_SOURCE'].endswith('F'):
                info[c]['f'] = 1
            info[c]['g'] = r['CARRIER_GROUP_NEW']
            route_s, carrier_s = shares[ym]
            split = route_s.get((c, r['ORIGIN'], r['DEST'])) or carrier_s.get(c) or {c: 1.0}
            for b, w in split.items():
                flights[ym][(r['ORIGIN_AIRPORT_ID'], r['DEST_AIRPORT_ID'], b)] += dep * w

    for m in ready:
        if not flights[m]:
            print(f'  WARNING {m}: no departures found, month skipped', file=sys.stderr)
            continue
        n = write_ledger(m, flights[m], carriers[m])
        print(f'  {m}: {n} route-brand rows, {sum(flights[m].values()):,.0f} departures', file=sys.stderr)
        if unknown[m]:
            print(f'  WARNING {m}: {unknown[m]:,.0f} departures at airports missing from ref/airports.csv '
                  f'were left out; refresh it with --airports', file=sys.stderr)

if __name__ == '__main__':
    main()
