"""Summarise a data refresh for its pull request: months added and dropped, departures a day for
each new month against the month before, the busiest airports, file sizes, and build warnings.

  python3 pipeline/report.py BEFORE_DIR AFTER_DIR [--log build.log] [--out pr.md] [--title-out title.txt]

The title starts with "Needs a look" when a new month moves more than 20% nationwide, loses more
than a tenth of its airports, or the build warned.
"""
import argparse, calendar, gzip, json, sys
from pathlib import Path

FILES = ['meta.json', 'summary.json', 'routes.json', 'basemap.json']

def load(d):
    meta = json.loads((d / 'meta.json').read_text())
    summary = json.loads((d / 'summary.json').read_text())
    return meta, summary

def days(ym):
    return calendar.monthrange(int(ym[:4]), int(ym[5:]))[1]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('before'); ap.add_argument('after')
    ap.add_argument('--log'); ap.add_argument('--out'); ap.add_argument('--title-out')
    a = ap.parse_args(); before, after = Path(a.before), Path(a.after)

    (m0, _), (m1, s1) = load(before), load(after)
    added = [m for m in m1['months'] if m not in m0['months']]
    dropped = [m for m in m0['months'] if m not in m1['months']]
    months = m1['months']; codes = [x['c'] for x in m1['airports']]

    def per_month(i):
        total, by_ap = 0.0, {}
        for (ap_i, _), f in zip(s1['k'], s1['f']):
            total += f[i]; by_ap[ap_i] = by_ap.get(ap_i, 0) + f[i]
        return total / days(months[i]), {codes[k]: v / days(months[i]) for k, v in by_ap.items() if v > 0}

    flags, lines = [], []
    warnings = [l.strip() for l in Path(a.log).read_text().splitlines() if 'WARNING' in l] if a.log else []
    if warnings:
        flags.append('the build printed warnings')

    lines += ['## New months', '', '| Month | Departures a day | vs month before | US airports with flights |', '|---|---:|---:|---:|']
    for ym in added:
        i = months.index(ym)
        tot, aps = per_month(i)
        if i == 0:
            lines.append(f'| {ym} | {tot:,.0f} | — | {len(aps)} |'); continue
        ptot, paps = per_month(i - 1)
        ch = tot / ptot - 1 if ptot else 0
        lines.append(f'| {ym} | {tot:,.0f} | {ch:+.1%} | {len(aps)} ({len(aps) - len(paps):+d}) |')
        if abs(ch) > 0.2:
            flags.append(f'{ym} departures moved {ch:+.0%}')
        if paps and len(aps) < 0.9 * len(paps):
            flags.append(f'{ym} lost {len(paps) - len(aps)} airports')

    if added and months.index(added[-1]) > 0:
        i = months.index(added[-1]); _, aps = per_month(i); _, paps = per_month(i - 1)
        lines += ['', f'## Busiest airports, {months[i]}', '', f'| Airport | Departures a day | {months[i - 1]} |', '|---|---:|---:|']
        for c, v in sorted(aps.items(), key=lambda x: -x[1])[:5]:
            lines.append(f'| {c} | {v:,.0f} | {paps.get(c, 0):,.0f} |')

    lines += ['', '## Files', '', '| File | Before | After | After, gzip |', '|---|---:|---:|---:|']
    for f in FILES:
        b, n = before / f, after / f
        kb = lambda p: f'{p.stat().st_size / 1024:,.0f} KB' if p.exists() else '—'
        gz = f'{len(gzip.compress(n.read_bytes())) / 1024:,.0f} KB' if n.exists() else '—'
        lines.append(f'| `{f}` | {kb(b)} | {kb(n)} | {gz} |')

    if warnings:
        lines += ['', '## Build warnings', ''] + [f'- `{w}`' for w in warnings]
    lines += ['', '## Before merging', '', '- [ ] `npm run dev`: the month slider ends at the newest month and a few hubs look right',
              '- [ ] After merging: `npm run build` and upload `dist/` to Cloudflare Pages']

    head = ['**Needs a look:** ' + '; '.join(flags) + '.', ''] if flags else []
    span = f'add {", ".join(added) or "no months"}' + (f'; drop {", ".join(dropped)}' if dropped else '')
    title = ('Needs a look: ' if flags else '') + f'Data: {span}'
    body = '\n'.join(head + [f'Refreshed from BTS: {span}. The window is now {months[0]} to {months[-1]}.', ''] + lines) + '\n'
    if a.out:
        Path(a.out).write_text(body)
    if a.title_out:
        Path(a.title_out).write_text(title + '\n')
    print(title); print(); print(body)

if __name__ == '__main__':
    main()
