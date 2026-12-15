# Who Flies Where

Which airlines serve which US airports, and where you can fly nonstop from any airport or city. Toggle airlines on and off, scrub by month,
switch between airports and metro areas, and see the routes flown from any airport or city.

Data: US DOT Bureau of Transportation Statistics.

- **T-100 Segment (All Carriers)** gives every nonstop route touching a US airport, by operating
  airline and month: scheduled passenger service only (class F).
- **Marketing Carrier On-Time Performance** credits regional flights (SkyWest, Republic, Envoy…)
  to the brand that sold them, using each month's own route-by-route shares.
- **Master Coordinate** gives airport positions and city markets. The basemap is
  [us-atlas](https://github.com/topojson/us-atlas) `states-10m`.

Hawaiian is merged into Alaska. Guam, Saipan and American Samoa are left off.

BTS data is a US government work in the public domain. The basemap is derived from us-atlas,
© Mike Bostock, [ISC license](https://github.com/topojson/us-atlas/blob/master/LICENSE), itself built from US Census Bureau cartographic boundaries.

## Commands

```bash
npm install
npm run data      # rebuild public/data/ from the monthly ledgers (Python 3, standard library only)
npm run dev       # local server
npm run build     # static site in dist/
```

Link previews need the site's absolute address. Put it in a `.env.local` file (gitignored) as
`SITE_URL=https://your.host/`, or pass `SITE_URL=… npm run build`. Without it the preview-image tags are left out.

## Data refresh

The site shows the latest 12 months. Each month lives in a small committed ledger,
`pipeline/months/YYYY-MM.json`: departures by route and selling airline, so it is downloaded from BTS once.

```bash
npm run data:fetch    # ask BTS for months newer than the latest ledger and download only those
npm run data:ingest   # turn the downloads in data/raw/ into ledgers
npm run data          # rebuild public/data/ from the latest 12 ledgers
```

The **Refresh flight data** GitHub Action runs the same three steps and opens a pull request with
the new months, departures a day against the month before, and file sizes. It never pushes to
`main` or deploys. Before its first run, turn on *Settings → Actions → General → Allow GitHub
Actions to create and approve pull requests*.

Load on BTS per run: one page load (150 KB) when nothing is new, the usual case. When a month
is new: that page, the month's on-time zip (~35 MB), the T-100 download form and the T-100 file
for its year (5–20 MB), one request at a time. Requests name this repo in their User-Agent and retry at most twice. About
0.6 GB a year in all. BTS publishes T-100 about three months after the month ends.

TranStats has outages. When it can't be reached, the run ends with a warning instead of failing and
tries again the next week. It fails once the newest month on the site is six months old, so a lasting break gets noticed.

### Raw downloads (`data/raw/`, not committed)

| File | Source |
|---|---|
| `t100_segment_all_<year>.zip` | TranStats → T-100 Segment (All Carriers), all fields, one year per file |
| `otp_mkt_<yyyy>_<mm>.zip` | `https://www.transtats.bts.gov/PREZIP/On_Time_Marketing_Carrier_On_Time_Performance_Beginning_January_2018_<yyyy>_<m>.zip` |
| `bts_master_coordinate.zip` | TranStats → Aviation Support Tables → Master Coordinate; only to refresh `pipeline/ref/airports.csv` (`ingest.py --airports`) |

A month is ingested only with its own on-time file, so it never borrows another month's regional
shares. The basemap source, us-atlas `states-10m.json`, is kept in `pipeline/ref/`.

## Output (`public/data/`)

| File | Contents | Loaded |
|---|---|---|
| `meta.json` | months, airports (pre-projected x/y), city markets, airlines and their groups | at start |
| `summary.json` | origin airport × airline: monthly departures | at start |
| `basemap.json` | state outlines as one pre-projected SVG path | at start |
| `routes.json` | route × airline: monthly departures | by the origin view |

## Size

| Download | gzip | brotli |
|---|---|---|
| First load: page, code, fonts, `meta` + `summary` + `basemap` | 233 KB | 203 KB |
| `routes.json`, fetched when an origin is picked | 297 KB | 225 KB |

The whole `dist/` is about 2.2 MB on disk (19 files); the transfer sizes above assume a host that compresses, as
GitHub Pages (gzip) and Cloudflare or Netlify (brotli) do. It stays small because the browser only gets
departures (no seats or other fields) as one route table plus an airport summary, stored as compact
12-month arrays that the app sums itself, and because the geography is pre-projected and simplified at
build time and the heat is drawn in the browser, so no map library or map tiles ship.
