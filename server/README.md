# OpenEVE server

The public record: it takes in what players' programs read in space and gives the combined picture
back to anyone. A Cloudflare Worker (`src/index.js`) with a D1 database (`migrations/`).

## What it holds

Only facts that are the same for every pilot in a system:

| Kind | What | Notes |
|---|---|---|
| `capital` | a capital ship on grid: the hull and how many | the hull must be a capital EVE knows; shown for 15 minutes, every sighting kept in the daily file; `GET /v1/capitals` lists the live ones |
| `checked` | somebody looked and saw no customs offices | so "none" can be told from "nobody looked" |
| `office` | who owns the customs office on a planet | the owner must be a corporation EVE knows by that name |
| `skyhook` | who owns the Orbital Skyhook on a planet | a planet has one or the other, so it is kept as that planet's `office` fact, marked as a skyhook (`skyhook: true` in answers, `what` in the daily file) |
| `pilots` | how many pilots were in Local | a number only; shown for an hour |
| `sig` | a signature on the Probe Scanner: id, group, and the site's name once scanned down | dropped when a program sees it gone |
| `structure` | an Upwell structure seen in a system | the name must start with the system's name |
| wormhole links | which systems a wormhole joins, with its type, lifetime and mass | ends by its type's lifetime, or sooner when a pilot's info window said so |

It never takes pilot names. A reporter is stored as a one-way hash of a random id the program makes
for itself.

## How the picture is made

- Every report of an owner, a structure or a connection is kept (`reports`). The picture (`facts`,
  `links`) is what the newest sighting says.
- A wrong report is corrected by the next pilot who looks: a newer sighting replaces an older one,
  an older one never overwrites a newer one.
- `agree` counts how many different programs have reported the current value since it last
  changed. One program repeating itself counts once.
- Once two programs agree, one program alone cannot overturn or remove that: its report is held as
  a claim until a second says the same.

## Getting the data out

`GET /data/latest.json` is the daily file: every customs office owner and structure on record, and every sighting of a capital ship on grid. It is
the supported way for anyone else to use the data, and any website may read it.

The addresses under `/v1/` are what the site's own pages and the program's panels read. They are
open to those pages only (other websites' pages are refused by the browser) and are not a promise:
they change with the pages. `src/index.js` lists them at its top.

## Staying inside a free database

Reads cost rows. Three things keep ordinary use inside Cloudflare's free allowance:

- answers that may be kept are kept at Cloudflare's edge, so many visitors cost one read;
- figures that need every row (totals, counts per region, the daily file) are worked out every few
  hours and saved;
- when the database cannot answer, the last good answer is given, marked with when it was true.

Rule for new code: nothing a page polls may read all of `facts` or `reports`.

## Running it here

```bash
npm install
```

```bash
npm test
```

starts it locally with a throwaway database and plays reports at it.

## Putting it on Cloudflare

Needs a Cloudflare API token with **Workers Scripts: Edit** and **D1: Edit** on the account.

1. `npx wrangler d1 create openeve` and put the id it prints into `wrangler.toml`.
2. `npx wrangler d1 migrations apply openeve --remote`
3. `npx wrangler deploy`

Then set `"public_url"` in the program's settings to the address Cloudflare gives.

## Putting it on a machine of your own

The same code runs without Cloudflare, with the record in one SQLite file. Needs Node 22.5 or newer
and nothing else: no packages to install.

```bash
node node.mjs
```

It makes `data/openeve.db`, brings it up to date from `migrations/`, serves the website and the
addresses under `/v1` and `/data`, and does the hourly read of EVE's public API itself. Settings are
environment variables: `OPENEVE_DB` (the file), `PORT` and `HOST` (default `127.0.0.1:8787`), and
`OPENEVE_SITE=0` to leave the website's files to something else.

```bash
npm run test:node
```

plays the same checks at it that `npm test` plays at the Cloudflare version.

### Freeports

The map can pick out systems with a structure anyone may dock at, and the structures of a system are
marked "freeport". That comes from EVE's own list of public structures (`/universe/structures/`), which
names them by id only: a structure's name, system and type are told to a logged-in character, and
this server has no logins. So someone who has one looks the list up and leaves the result beside the
database as `freeports.json` (or wherever `OPENEVE_FREEPORTS` says):

```json
{"structures": [{"system_id": 30000142, "name": "Jita - Some Market", "type": "Fortizar"}]}
```

The file is read at start and again within ten minutes of changing. A structure on record counts as
a freeport when its name is on its system's list. With no file the freeport choices do not show.

To bring a record over from D1, take a copy with `tools/backup.sh` and load it into an empty file
before the first start, as one transaction (statement by statement it takes minutes):
`(echo 'BEGIN;'; gunzip -c <copy>.sql.gz; echo 'COMMIT;') | sqlite3 data/openeve.db`.

Put it behind something that speaks HTTPS and caches (a reverse proxy, or a tunnel to a CDN). The
answers carry `cache-control` headers that say how long each may be kept.
