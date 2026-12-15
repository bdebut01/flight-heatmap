"""Download the BTS files for months newer than the latest ledger, and nothing else.

One page load (the T-100 table's field list) tells us the newest month BTS has published. When
there is nothing new, that page is the only request. For each new month: that month's Marketing
Carrier On-Time zip, plus the T-100 Segment year file holding it (the download form, then one
download covering every new month in that year). Files already in --raw are not downloaded again.
Requests go one at a time.

  python3 pipeline/fetch.py [--raw data/raw] [--check]

--check only reports what would be downloaded. Prints the months it fetched; on GitHub Actions
it also sets the step output `months` (space separated, empty when nothing is new).

When TranStats can't be reached (it has outages), the run ends without error and tries again next
week, unless the newest ledger is OVERDUE months old: then it fails, so a lasting break gets noticed.
"""
import argparse, datetime, http.client, http.cookiejar, os, re, sys, time, urllib.error, urllib.parse, urllib.request, zipfile
from pathlib import Path
from bts import ledger_months, month_index, month_of, open_csv

CHECK_PAGE = 'https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FMG'
T100_PAGE = 'https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ=FMG&QO_fu146_anzr=Nv4%20Pn44vr45'
OTP_URL = 'https://www.transtats.bts.gov/PREZIP/On_Time_Marketing_Carrier_On_Time_Performance_Beginning_January_2018_{y}_{m}.zip'
AGENT = 'who-flies-where-data-refresh/1.0 (+https://github.com/bdebut01/flight-heatmap)'
MONTHS = {n: i for i, n in enumerate(['january', 'february', 'march', 'april', 'may', 'june', 'july',
                                       'august', 'september', 'october', 'november', 'december'], 1)}
MAX_MONTHS = 12          # never fetch more than one window's worth in a run
RETRY_WAITS = (30, 120)  # seconds before the 2nd and 3rd attempt
OVERDUE = 6              # months behind today; T-100 normally lags 3-4

class Client:
    """Sequential requests with a session cookie, an honest User-Agent, retries and a tally."""
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.requests = 0; self.bytes = 0; self.url = None   # url: where the last request ended up

    def fetch(self, url, data=None, dest=None, timeout=60):
        """Body as text, or streamed to dest. Returns None on 404 (not published yet)."""
        body = urllib.parse.urlencode(data).encode() if data else None
        for attempt in range(len(RETRY_WAITS) + 1):
            req = urllib.request.Request(url, data=body, headers={'User-Agent': AGENT})
            self.requests += 1
            try:
                with self.opener.open(req, timeout=timeout) as r:
                    self.url = r.geturl()
                    if dest is None:
                        raw = r.read(); self.bytes += len(raw)
                        return raw.decode('utf-8', 'replace')
                    tmp = dest.with_suffix('.part')
                    with open(tmp, 'wb') as f:
                        while chunk := r.read(1 << 20):
                            f.write(chunk); self.bytes += len(chunk)
                    if not zipfile.is_zipfile(tmp):
                        tmp.unlink()
                        raise RuntimeError(f'{url} did not return a zip (content-type {r.headers.get("Content-Type")})')
                    tmp.replace(dest)
                    return dest
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                err = e
            except (OSError, http.client.HTTPException) as e:   # dropped connections, timeouts, short reads
                err = e
            if attempt < len(RETRY_WAITS):
                print(f'  {err}; retrying in {RETRY_WAITS[attempt]}s', file=sys.stderr)
                time.sleep(RETRY_WAITS[attempt])
        raise RuntimeError(f'{url}: {err}')

def latest_published(page):
    m = re.search(r'Latest Available Data:\s*([A-Za-z]+)\s+(\d{4})', page or '')
    if not m or m[1].lower() not in MONTHS:
        raise RuntimeError(f'could not read "Latest Available Data" from {CHECK_PAGE}')
    return f'{m[2]}-{MONTHS[m[1].lower()]:02d}'

def t100_form(page, year):
    """The download form's fields for one year, all columns, zipped (as the site's own button sends)."""
    hidden = dict(re.findall(r'<input type="hidden" name="([^"]+)" id="[^"]*" value="([^"]*)"', page))
    fields = re.findall(r'<input id="([A-Z_0-9]+)" type="checkbox" name="\1"', page)
    if '__VIEWSTATE' not in hidden or not fields:
        raise RuntimeError('the T-100 download form has changed; update t100_form()')
    data = {k: hidden[k] for k in ('__VIEWSTATE', '__VIEWSTATEGENERATOR', '__EVENTVALIDATION') if k in hidden}
    data.update({'__EVENTTARGET': '', '__EVENTARGUMENT': '', '__LASTFOCUS': '', 'cboGeography': 'All',
                 'cboYear': str(year), 'cboPeriod': 'All', 'btnDownload': 'Download', 'chkDownloadZip': 'on'})
    data.update({f: 'on' for f in fields})
    return data

def months_in(t100_zip):
    return {f"{r['YEAR']}-{int(r['MONTH']):02d}" for r in open_csv(t100_zip)} if t100_zip.exists() else set()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--raw', default='data/raw')
    ap.add_argument('--check', action='store_true', help='report what is new without downloading')
    a = ap.parse_args(); raw = Path(a.raw); raw.mkdir(parents=True, exist_ok=True)

    have = ledger_months()
    if not have:
        sys.exit('no ledgers in pipeline/months to update from')
    client = Client()
    try:
        page = client.fetch(CHECK_PAGE)
    except RuntimeError as e:   # unreachable after the retries
        behind = month_index(datetime.date.today().strftime('%Y-%m')) - month_index(have[-1])
        if behind >= OVERDUE:
            raise RuntimeError(f'BTS is unreachable and the newest ledger, {have[-1]}, is {behind} months old: {e}')
        note = f'BTS TranStats is unreachable ({e}); nothing fetched, trying again next run'
        print(f'::warning::{note}' if os.environ.get('GITHUB_ACTIONS') else f'  {note}')
        return output([])
    latest = latest_published(page)
    new = [month_of(i) for i in range(month_index(have[-1]) + 1, month_index(latest) + 1)][-MAX_MONTHS:]
    print(f'  newest ledger {have[-1]}, BTS has through {latest}: {len(new)} new month(s) {" ".join(new)}', file=sys.stderr)

    ready = []
    if new and not a.check:
        # on-time files first: a month whose file isn't out yet waits, and so do the months after it
        for ym in new:
            dest = raw / f'otp_mkt_{ym[:4]}_{ym[5:]}.zip'
            if not dest.exists() and client.fetch(OTP_URL.format(y=ym[:4], m=int(ym[5:])), dest=dest, timeout=600) is None:
                print(f'  {ym}: on-time file not published yet; waiting for it', file=sys.stderr)
                break
            ready.append(ym)
        page = None
        for year in sorted({ym[:4] for ym in ready}):
            dest = raw / f't100_segment_all_{year}.zip'
            need = {ym for ym in ready if ym[:4] == year}
            if need <= months_in(dest):
                continue
            if page is None:
                page = client.fetch(T100_PAGE)
                if 'Homepage.asp' in (client.url or ''):
                    raise RuntimeError(f'the T-100 download page sends visitors to the TranStats homepage ({T100_PAGE}); '
                                       f'when BTS restores it, re-run, or put t100_segment_all_{year}.zip in {raw} by hand')
            client.fetch(T100_PAGE, data=t100_form(page, year), dest=dest, timeout=600)
            missing = need - months_in(dest)
            if missing:
                raise RuntimeError(f'T-100 {year} download lacks {", ".join(sorted(missing))}')

    print(f'  {client.requests} request(s) to BTS, {client.bytes / 1e6:.1f} MB downloaded', file=sys.stderr)
    output(ready)

def output(months):
    print(' '.join(months))
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            f.write(f'months={" ".join(months)}\n')

if __name__ == '__main__':
    main()
