"""Build the app's data files from the latest monthly ledgers (pipeline/months, see ingest.py).

Inputs:  pipeline/months/YYYY-MM.json, pipeline/ref/airports.csv, pipeline/ref/us-atlas-states-10m.json.
Outputs (public/data/): meta.json, summary.json, routes.json, basemap.json.

Standard library only:  python3 pipeline/build.py [--months 12] [--prune] [--out public/data]
--prune deletes ledgers older than the window.
"""
import argparse, collections, json, math, re, sys
from pathlib import Path
from bts import ATLAS, ledger_months, ledger_path, load_airports, read_ledger

INSETS = {'AK', 'HI', 'PR', 'VI'}
W, H = 2200, 1360                        # projected map space

# ---------------------------------------------------------------- projection
def albers(lat, lon, lat0, lon0, p1, p2):
    r = math.radians
    n = (math.sin(r(p1)) + math.sin(r(p2))) / 2
    c = math.cos(r(p1)) ** 2 + 2 * n * math.sin(r(p1))
    rho = lambda la: math.sqrt(c - 2 * n * math.sin(r(la))) / n
    th = n * r(lon - lon0)
    return rho(lat) * math.sin(th), rho(lat0) - rho(lat) * math.cos(th)

_conus = lambda la, lo: albers(la, lo, 37.5, -96, 29.5, 45.5)
_X0 = min(_conus(48, -124.8)[0], _conus(40, -124.4)[0])
_X1 = _conus(45, -66.9)[0]
_Y1 = _conus(49.4, -95)[1]
_PAD = 60
_SC = (W - 2 * _PAD - 40) / (_X1 - _X0)

def project(lat, lon, region):
    """Lower 48 in Albers; Alaska, Hawaii and Puerto Rico/USVI as insets."""
    if region == 'AK':
        if lon > 0:
            lon -= 360
        x, y = albers(lat, lon, 62, -154, 55, 65); s = _SC * 0.24
        return 250 + x * s, H - 190 - y * s
    if region == 'HI':
        x, y = albers(lat, lon, 20.5, -157, 18, 22); s = _SC * 0.8
        return 640 + x * s, H - 85 - y * s
    if region in ('PR', 'VI'):
        x, y = albers(lat, lon, 18.2, -66, 17, 19); s = _SC * 1.1
        return 1990 + x * s, H - 120 - y * s
    x, y = _conus(lat, lon)
    return _PAD + (x - _X0) * _SC, _PAD + 75 + (_Y1 - y) * _SC

region_of = lambda state: state if state in INSETS else 'US'

# ---------------------------------------------------------------- names
NAMES = {
    'AA': 'American', 'DL': 'Delta', 'UA': 'United', 'WN': 'Southwest', 'AS': 'Alaska', 'B6': 'JetBlue',
    'F9': 'Frontier', 'G4': 'Allegiant', 'NK': 'Spirit', 'MX': 'Breeze', 'SY': 'Sun Country', 'XP': 'Avelo',
    '9K': 'Cape Air', 'GV': 'Grant Aviation', '9X': 'Mokulele', 'K2': 'Yute Commuter', '8E': 'Bering Air',
    'LF': 'Contour', 'KG': 'Denver Air Connection', 'M5': 'Kenmore Air', '8V': 'Wright Air', 'J5': 'Alaska Seaplanes',
    'AC': 'Air Canada', 'QK': 'Air Canada Jazz', 'RV': 'Air Canada Rouge', 'WS': 'WestJet', 'Y4': 'Volaris',
    'AM': 'Aeroméxico', 'BA': 'British Airways', 'CM': 'Copa', 'AV': 'Avianca', 'TA': 'Avianca El Salvador',
    'LH': 'Lufthansa', 'AF': 'Air France', 'VS': 'Virgin Atlantic', 'TK': 'Turkish Airlines', 'EI': 'Aer Lingus',
    'JL': 'Japan Airlines', 'NH': 'ANA', 'KE': 'Korean Air', 'FI': 'Icelandair', 'VB': 'VivaAerobus',
    'PD': 'Porter', 'P3': 'Porter', 'ZW': 'Air Wisconsin', '2NQ': 'Fly The Whale',
}

def clean_name(code, raw_name):
    if code in NAMES:
        return NAMES[code]
    n = raw_name
    m = re.search(r'\(([^)]+)\)\s*$', n)
    if m and not re.search(r'\b(PACL|PAI)\b', m[1]):
        n = m[1]
    m = re.search(r'\bd/?b/?a/?\s+(.+?)(\s+d/?b/?a.*)?$', n, re.I)
    if m:
        n = m[1]
    n = re.sub(r'\s*\b(Inc\.?|LLC|L\.L\.C\.|Co\.|Corp\.?|Corporation|Ltd\.?|Limited|Plc|LP|S\.?A\.?( de C\.?V\.?)?|A\.O\.)\s*$', '', n, flags=re.I)
    return re.sub(r'\s+', ' ', n).strip(' ,')

# ---------------------------------------------------------------- basemap
def basemap(atlas_path):
    topo = json.load(open(atlas_path))
    (sx, sy), (tx, ty) = topo['transform']['scale'], topo['transform']['translate']
    arcs = []
    for a in topo['arcs']:
        x = y = 0; pts = []
        for dx, dy in a:
            x += dx; y += dy; pts.append((x * sx + tx, y * sy + ty))
        arcs.append(pts)
    def ring(idx):
        out = []
        for i in idx:
            pts = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.extend(pts if not out else pts[1:])
        return out
    def rdp(pts, eps):
        if len(pts) < 3:
            return pts
        (x1, y1), (x2, y2) = pts[0], pts[-1]
        dx, dy = x2 - x1, y2 - y1; L = math.hypot(dx, dy) or 1
        d = [abs(dy * (x - x1) - dx * (y - y1)) / L for x, y in pts[1:-1]]
        i = max(range(len(d)), key=d.__getitem__)
        return rdp(pts[:i + 2], eps)[:-1] + rdp(pts[i + 1:], eps) if d[i] > eps else [pts[0], pts[-1]]
    fips_region = {'02': 'AK', '15': 'HI', '72': 'PR', '78': 'VI'}
    sys.setrecursionlimit(20000)
    parts = []
    for g in topo['objects']['states']['geometries']:
        if g['id'] in ('60', '66', '69'):
            continue
        reg = fips_region.get(g['id'], 'US')
        for poly in (g['arcs'] if g['type'] == 'MultiPolygon' else [g['arcs']]):
            for rg in poly:
                pts = [project(la, lo, reg) for lo, la in ring(rg)]
                if pts[0] == pts[-1]:
                    pts = pts[:-1]
                if len(pts) < 3:
                    continue
                h = len(pts) // 2
                p = rdp(pts[:h + 1], 1.0)[:-1] + rdp(pts[h:], 1.0)
                if len(p) >= 3:
                    parts.append('M' + 'L'.join(f'{x:.0f} {y:.0f}' for x, y in p) + 'Z')
    return ''.join(parts)

# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--months', type=int, default=12, help='how many of the latest months to show')
    ap.add_argument('--prune', action='store_true', help='delete ledgers older than the window')
    ap.add_argument('--out', default='public/data')
    a = ap.parse_args(); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)

    have = ledger_months()
    if not have:
        sys.exit('no ledgers in pipeline/months; run pipeline/ingest.py first')
    window = have[-a.months:]
    if a.prune:
        for m in have[:-a.months]:
            ledger_path(m).unlink(); print(f'  pruned {m}', file=sys.stderr)

    mc = load_airports()
    flights = collections.defaultdict(float)   # (ym, o_id, d_id, brand) -> departures
    carrier_name, foreign, cgroup = {}, set(), {}
    for ym in window:
        led = read_ledger(ym)
        for c, info in led['carriers'].items():
            if 'n' in info:
                carrier_name.setdefault(c, info['n'])
            if info.get('f'):
                foreign.add(c)
            if 'g' in info:
                cgroup[c] = info['g']
        for o, d, b, v in led['flights']:
            flights[(ym, str(o), str(d), b)] += v

    months = sorted({k[0] for k in flights}); mi = {m: i for i, m in enumerate(months)}; M = len(months)

    # airports: US ones that appear, then foreign destinations; markets for the Cities view
    used = {k[1] for k in flights} | {k[2] for k in flights}
    us_ids = sorted((i for i in used if mc[i]['AIRPORT_COUNTRY_CODE_ISO'] == 'US'), key=lambda i: mc[i]['AIRPORT'])
    fx_ids = sorted((i for i in used if mc[i]['AIRPORT_COUNTRY_CODE_ISO'] != 'US'), key=lambda i: mc[i]['AIRPORT'])
    aidx = {i: n for n, i in enumerate(us_ids + fx_ids)}
    dep_by_ap = collections.Counter()
    for k, v in flights.items():
        dep_by_ap[k[1]] += v
    market_names, market_idx, mpos = [], {}, collections.defaultdict(lambda: [0.0, 0.0, 0.0])
    airports = []
    for i in us_ids:
        m = mc[i]; x, y = project(float(m['LATITUDE']), float(m['LONGITUDE']), region_of(m['AIRPORT_STATE_CODE']))
        mk = m['DISPLAY_CITY_MARKET_NAME_FULL'].replace(' (Metropolitan Area)', '')
        if mk not in market_idx:
            market_idx[mk] = len(market_names); market_names.append(mk)
        w = dep_by_ap[i] or 1e-6; p = mpos[mk]; p[0] += x * w; p[1] += y * w; p[2] += w
        airports.append({'c': m['AIRPORT'], 'n': m['DISPLAY_AIRPORT_NAME'], 'ci': m['DISPLAY_AIRPORT_CITY_NAME_FULL'],
                         'mk': market_idx[mk], 'x': round(x, 1), 'y': round(y, 1)})
    for i in fx_ids:
        m = mc[i]
        airports.append({'c': m['AIRPORT'], 'n': m['DISPLAY_AIRPORT_NAME'], 'ci': m['DISPLAY_AIRPORT_CITY_NAME_FULL'], 'f': 1})
    markets = [{'n': n, 'x': round(mpos[n][0] / mpos[n][2], 1), 'y': round(mpos[n][1] / mpos[n][2], 1)} for n in market_names]

    # brands, ordered by total departures
    btot = collections.Counter()
    for k, v in flights.items():
        btot[k[3]] += v
    group = lambda c: 'foreign' if c in foreign else ('us' if cgroup.get(c) in ('2', '3') else 'regional')
    blist = sorted((b for b in btot if btot[b] >= 1), key=lambda b: (-round(btot[b], 3), b))   # ties by code, so rebuilds match
    bidx = {b: n for n, b in enumerate(blist)}
    brands = [{'c': b, 'n': clean_name(b, carrier_name.get(b, b)), 'g': group(b)} for b in blist]

    # tier 1: origin airport x brand x month departures
    s_f = collections.defaultdict(lambda: [0.0] * M)
    for (ym, o, d, b), v in flights.items():
        if b in bidx:
            s_f[(aidx[o], bidx[b])][mi[ym]] += v
    skeys = sorted(k for k in s_f if round(sum(s_f[k])) >= 1)
    summary = {'k': [list(k) for k in skeys], 'f': [[round(v) for v in s_f[k]] for k in skeys]}

    # tier 2: route x brand x month departures
    r_f = collections.defaultdict(lambda: [0.0] * M)
    for (ym, o, d, b), v in flights.items():
        if b in bidx:
            r_f[(aidx[o], aidx[d], bidx[b])][mi[ym]] += v
    rkeys = sorted(k for k in r_f if any(round(v) >= 1 for v in r_f[k]))
    routes = {'k': [list(k) for k in rkeys], 'f': [[round(v) for v in r_f[k]] for k in rkeys]}

    meta = {'months': months, 'W': W, 'H': H, 'nUS': len(us_ids), 'airports': airports, 'markets': markets, 'brands': brands,
            'source': 'BTS T-100 Segment (All Carriers); regional flights credited to the selling brand using BTS Marketing Carrier On-Time data'}
    dump = lambda name, obj: (out / name).write_text(json.dumps(obj, separators=(',', ':'), ensure_ascii=False))
    dump('meta.json', meta); dump('summary.json', summary); dump('routes.json', routes)
    dump('basemap.json', {'d': basemap(ATLAS)})
    for f in sorted(out.glob('*.json')):
        print(f'  {f.name}: {f.stat().st_size / 1e6:.2f} MB', file=sys.stderr)
    print(f'  {M} months, {len(us_ids)} US airports, {len(fx_ids)} foreign, {len(brands)} brands, '
          f'{len(skeys)} airport-brand pairs, {len(rkeys)} route-brand pairs', file=sys.stderr)

if __name__ == '__main__':
    main()
