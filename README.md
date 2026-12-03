# OpenEVE

A set of small tools for EVE Online that sit over the game window, and an open record of New Eden
that fills itself in while people play. For Windows and macOS.

Two pieces work together:

- **The program** (`openeve/`) reads what is on your screen and in
  EVE's own log files, and shows panels over the game.
- **The public record** (`server/`, <https://openeve.space>) takes what everyone's program reads that
  is the same for every pilot, and gives the combined picture back to anyone.

## What is in it

Each of these is its own panel or switch. Use the ones you want and leave the rest off; none of
them needs another.

| Part | What it gives you |
|---|---|
| **Add-ons** | Extras that ask a service other than OpenEVE, so they stay out until you install them. The first: a Pilots panel from zKillboard. See [Add-ons](#add-ons). |
| **Client previews** | A small live picture of each of your clients. Click one to bring that client forward. Local only. |
| **Offices & skyhooks** | Who owns the customs office on each planet of the system you are in, or the Orbital Skyhook that stands in its place in sovereign null. |
| **Helper** | Hub, a small figure over the game: walks you through setting up the first time, then rolls about and now and then gives a tip about the program or says a new version is out. He says nothing about what happens in the game. Local only. |
| **Log** | What the program noticed for your pilot: systems entered, Local chat, who shot at you, wormholes taken, timers read. Local only. |
| **Map** | The region's gates as a schematic or in space, with last-hour jumps, kills and pilot counts. |
| **Pilots in Local** | How many pilots are in Local, as a number. |
| **Plugins** | Lines from a service you run yourself, shown in the panels on your machine only. See [docs/plugins.md](docs/plugins.md). |
| **Scanned sites** | Combat, relic, data, gas and ore sites someone has scanned down, while they last. |
| **Ships** | Which hulls are on grid and on scan, with capitals called out, and a list of what you have seen where. Local only, except capitals on grid: those go to the record as a hull and a number. |
| **Structures** | Upwell structures seen in the system. |
| **System** | Security, region, last-hour activity, neighbouring systems, and how often you have been here. |
| **Thera and Turnur** | The nearest open connections from where you are, from EVE-Scout. |
| **Wormholes** | The system's class, effect and statics; open connections; the chain around you as a map. |

The website shows the same record without the program: look up a system, a region or a
corporation, browse open wormhole chains, or take the [daily data file](#the-data).

## What it reads, and what it never touches

It only reads from **outside** the game:

- the chat and game log files EVE writes itself;
- the clipboard, when you copy something while EVE is in front;
- a picture of the EVE window, taken by the operating system, read as text.

It never reads the client's memory, never injects anything, and never sends the client a key press
or a click. Client previews only show a window and bring it to the front, the way clicking it in the
task bar or Dock would.

### How it knows where you are

By itself, from the log files and the picture of the window: the Local chat log says which system the channel changed
to, the game log says "Jumping from A to B" as a jump begins, and the system's name is read off the
top of the info panel. The names are checked against the list of systems, which comes from the
public record.

So a fresh install follows you from system to system with no account, no settings, no private
server and no plugin. Those last two are extras for bringing in information of your own.

## What is shared, and what is not

Shared with the public record (switch: **Share with the public record** in the HUD menu):

| What | Read from |
|---|---|
| Customs office and skyhook owners; "looked, none seen" | the overview, on entering a system |
| Pilots in Local, as a number | the chat window's Local tab |
| Capital ships on grid: the hull and how many | the Overview's Type column (only with ship reading on) |
| Signatures: id, group, and the site's name once fully scanned | the Probe Scanner window |
| Signatures that are gone | the Probe Scanner window, sorted by ID |
| Structures | the overview (only with their type) |
| Wormhole connections, with the signature id, type, lifetime, mass, size | Selected Item, the Probe Scanner, the wormhole's Show Info window, and the jump itself |

**Never shared:** pilot names, chat, what you copy, your route or destination, timers, your
character's name, anything from client previews, anything a plugin returns, anything an add-on looks up, who flies a ship or what it is called, and the ships around you other than capitals on grid. A program is known to
the record only by a random id it makes for itself, stored there as a one-way hash.

The record keeps itself honest by counting: the newest sighting is the picture, and once two
different programs agree on something, one program alone cannot overturn it.

## Install

Download the build for your system from <https://openeve.space/?get> or from this repository's
[releases](https://github.com/saidthefox/openeve/releases/latest), unpack it, and start `OpenEVE`. It works with no settings and no
account: the public record's address is built in.

- **Windows** asks for nothing. The game must run in **Fixed Window** or **Windowed** mode. If text
  reading fails with "no text-reading language installed", add English under Settings > Time &
  language > Language & region.
- **macOS** asks for Screen Recording and Local Network. On its first start the program opens a
  window that says so, with a button to the right page of System Settings and one to restart it
  (macOS only lets a restarted program use the permission). The download is not signed with an
  Apple developer account, so the first start needs right-click > Open.

The builds are unsigned for now, so both systems warn before the first start.

From source (Python 3.10 or newer):

```bash
python -m pip install -e ".[dev]"
```

```bash
python -m openeve
```

## Using it

- The first time you start it, **Hub**, the helper, talks you through setting up: starting EVE,
  attaching the panels to your pilot, moving them, and what is shared. After that he stays on the
  client: drag him anywhere, click him to hush him, or untick **Helper** in the HUD menu to send
  him away. **Show the tour again** in the tray menu brings the tour back.

- With one client open the panels go over it by themselves. With several, the tray or menu-bar item
  (the OpenEVE mark: a hub with computers on blue cords) lists your logged-in clients, and **Attach to <character>** lays the panels over that one.
- Drag a panel by its top strip, resize it by its edges or corner, roll it up with a double-click.
  Positions and sizes are remembered per character.
- The small **HUD** button inside the client opens the menu: which panels to show, what the reader
  looks for, which pilot to attach to. It closes a second after the pointer leaves it.
- **Updates:** once a day the program asks the record for the newest version's number. When there
  is a newer one it says so once, and **Get the update** at the top of the tray menu and of the HUD
  menu opens the download page in your browser. The program never downloads or replaces itself.
- **Highlight boxes** draws boxes around the parts of the client the reader is looking at.
- **Other clients** (under Show) turns on client previews. Right-click a preview for its options:
  hide a pilot, arrange in a column, size, see-through, grow under the pointer.
- For ships: the Overview or the Directional Scanner must show its **Type** column. Only that column is
  read (hull names); pilots' and ships' given names are not. See [Ships and capitals](#ships-and-capitals).
- For wormholes: keep the Probe Scanner open and sorted by ID. Sitting on a hole and jumping records
  the connection; opening the hole's Show Info first adds its lifetime and mass.

## Ships and capitals

Switch on **Ships in the overview and scanner** (under what the reader looks for) and the program
reads the **Type** column of two windows: the Overview, which is what is **on grid** with you, and
the Directional Scanner, which is what is **on scan**. It reads hull names only and counts them. It
does not read who is flying a ship or what the ship is called.

A hull counts as a **capital** when EVE puts it in one of these groups:

| Group | Hulls, for example |
|---|---|
| Titan | Avatar, Erebus, Ragnarok, Leviathan |
| Supercarrier | Nyx, Aeon, Hel, Wyvern |
| Carrier | Thanatos, Archon, Nidhoggur, Chimera |
| Dreadnought and Lancer Dreadnought | Revelation, Moros, Naglfar, Phoenix |
| Force Auxiliary | Apostle, Ninazu, Lif, Minokawa |
| Capital Industrial Ship | Rorqual |

Titans and supercarriers (the supercapitals) are called out the same way as the other capitals,
each by its hull name. Freighters and jump freighters are not counted as capitals.

What you get when one is spotted:

- **On grid:** a red line in the System panel, `CAPITAL ON GRID: Nyx, 2 Revelation`, and your
  system's alert sound, once for each capital that arrives. One already there when you land is
  called out too.
- **On scan:** an amber line, `Capital on scan: Avatar`, with no sound. Capitals already called out
  on grid are not repeated.
- **Ships panel:** everything on grid and on scan by hull, capitals first and in red, and under it
  the hulls you have seen lately and in which system.
- **Log panel:** a row such as `capital on grid in Amamake: Nyx`.

Other ships get one plain line each for grid and scan: a count and the commonest hulls.

### What is shared

**Capitals on grid go to the public record.** The program sends the hull and how many of it are on
grid, when one arrives, when the number changes, and every five minutes while it stays. It sends
nothing about who flies it or what the ship is called, because it never reads those.

- This covers every capital on your grid, **your own side's included**. If you would rather not
  report where your fleet's capitals are, switch ship reading off, or switch sharing off.
- The site shows a sighting for 15 minutes after it was last seen: on the system's page, on the
  region map (the system glows red) and on the front page.
- Every sighting is kept in the daily data file (`/data/latest.json`): system, hull, the most seen
  at once, first and last seen.
- Anyone can ask for the live list at `/v1/capitals`.

Everything else about ships stays on your computer: the other hulls on grid, everything on scan
(capitals too), and the list of hulls you have seen, which holds the last 400 sightings in the
program's own storage.

## Add-ons

A tick box in the options menu is for what the program does on its own or with the public record.
An **add-on** makes your computer ask some other service, which then learns something about what
you are doing. So an add-on is left out until you install it, and its entry says who it asks and
what they are told. Tray menu, **Add-ons…**, then Install; Remove takes it out again.

Add-ons ship with the program. Nothing is downloaded when you install one: installing is your say
that this computer may ask that service.

### Pilots (zKillboard)

A Pilots panel: who is in Local with you, their corporation and alliance, kills and losses, how
dangerous zKillboard rates them, and what they flew this week. The most active come first.

1. Install it (tray menu, Add-ons…).
2. In the game, click in the Local member list, select all (Ctrl+A / Cmd+A) and copy.
3. The panel fills in over the next moments. Pilots who speak in Local are added by themselves.

| | |
|---|---|
| Who is asked | EVE's own API (`esi.evetech.net`) for the character, corporation and alliance; zKillboard (`zkillboard.com`) for the figures. Straight from your computer. |
| What they are told | The names in the list you copied and of pilots who spoke in Local. Both see your internet address, as any website does. |
| What OpenEVE is told | Nothing. The names never go to the public record, and the panel's page asks it nothing. |
| How fast | zKillboard is a free service run by one person, so it is asked about one pilot every second or so, and each answer is kept for a day (`pilots.json` in the state folder). A full Local takes a minute the first time. If zKillboard says it is busy it is left alone for ten minutes. |

Your own characters are left out. With a private server set for the panels, that server's Pilots
panel is shown instead.

## Plugins

A plugin is a small service **you** run. The program asks it about each system you enter and shows
its answer as a few lines in the panels, on your machine only. Nothing a plugin returns goes to the
public record, and the public record never sees the plugin.

- How it works and the rules: [docs/plugins.md](docs/plugins.md)
- A working example in one file: [docs/examples/plugin_example.py](docs/examples/plugin_example.py)
- Instructions you can hand to an AI assistant to write one for you:
  [docs/plugin-prompt.md](docs/plugin-prompt.md)

## A private server (optional)

The program can also report to a server of your own, set as **Private server** in the settings
window with the tokens that server gave. This is separate from the public record and off unless you
set it.

- It is for things that must never be public. A private server is sent what the public record is
  not: Local chat lines, the pilots seen in a fight, timers, and your character's name.
- It adds one panel that only it can fill, **Pilots**, and may serve its own versions of the
  others. The System panel always comes from the public record when one is set, so it looks
  the same for everyone.
- Nothing sent to a private server reaches the public record, and the public record is told
  nothing about it.

The server side is not part of this repository. For most uses a [plugin](#plugins) is the lighter
way to bring your own information into the panels: it needs one small address, not a whole server.

## The data

The record is free to use. One file holds every customs office owner and every structure on record,
made again once a day: <https://openeve.space/data/latest.json>.

Please take that file instead of reading the addresses the pages use. Those are limited, and other
websites cannot call them, so that the pages stay up for everyone on a free database.

## Status

| | macOS | Windows |
|---|---|---|
| Recorder, reader rules, sharing | in daily use | has run against a real client: customs offices and Local counts reached the record |
| Picture of the window | Quartz, in daily use | Win32 `PrintWindow` |
| Text reading | Apple Vision, which the rules were tuned on | Windows' built-in reader |
| Panels over the game | in daily use | little tried |
| Client previews | in use | the system's live thumbnails; **not yet run on a Windows machine** |
| Plugins | in use | same code; not yet tried |

Several reading rules have only met typed-in test text so far, not a live client: DED complexes,
relic and data site levels, end-of-life and critical wormholes.

## When something is wrong

```bash
python -m openeve windows
```

lists the EVE windows the system shows.

```bash
python -m openeve shot window.png
```

saves the picture the program gets of the client.

```bash
python -m openeve ocr window.png
```

prints the text read from that picture, row by row. Attach this to a report of anything read wrongly.

| | macOS | Windows |
|---|---|---|
| Settings (`config.json`, `plugins.json`, `addons.json`, layout) | `~/.config/openeve/` | `%APPDATA%\OpenEVE\` |
| State and log (`openeve.log`) | `~/.local/share/openeve/` | `%APPDATA%\OpenEVE\` |

**macOS keeps asking for Screen Recording although it is switched on.** macOS ties that switch to
one exact build of a program that is not signed by a registered developer, so after an update the
switch you see belongs to the old version. In the window that asks, choose **Reset and ask again**,
allow OpenEVE when macOS asks, then **Restart OpenEVE**. By hand: remove OpenEVE from the Screen
Recording list with the minus button (switching it off and on is not enough) and start it again.

The program was called Fox HUD before 0.3.0. The first start of a newer version moves its old folders
(`eve-hud`, `FoxHUD`) to these names, so settings and layouts carry over.

## Layout of the code

```
openeve/
  app.py            panels, tray item, HUD button and menu, highlight boxes, client previews (Qt)
  recorder.py       follows logs and clipboard, runs the reader, decides what a jump was
  share.py          what goes to the public record
  plugins.py        asks the user's own services and keeps only what the contract allows
  addons.py         the add-ons there are, and which ones are installed
  zkill.py          the zKillboard add-on: looks pilots up, slowly, and remembers them
  reader/           what a picture of the client says: the same rules on every system
    once.py           customs offices and structures on entering a system
    watch.py          route, current system, Local count, timers, Probe Scanner, wormhole info
    ships.py          hulls in the Type column of the Overview and the Directional Scanner
    parse.py          overview rows into (planet, owner)
  platform/         the only code that differs per operating system (mac.py, win.py)
server/
  src/index.js      the public record: report intake and the addresses the pages read (Cloudflare Worker + D1)
  src/space.js      systems, gates, distances, wormhole classes, Thera and Turnur (EVE-Scout)
  src/feeds.js      hourly figures from EVE's public API
  src/notable.js    which scanned sites make the public list
  site/             the website; the same pages serve as overlay panels
  migrations/       database changes, in order
  tools/backup.sh   full copy of the record to a dated file
docs/               plugins: the contract, an example, and a prompt for an AI assistant
tests/              reading rules on text from live clients; recorder; sharing; plugins; previews
```

A problem that shows on one system only belongs in `platform/`; a wrongly understood line belongs
in `reader/` and gets a test with the text as it was read.

## Building, releasing, and running your own record

`.github/workflows/build.yml` tests the program on Windows and macOS and tests the server on every
push. It builds both programs each time, and keeps the builds for `main` and for tags. Pushing a
tag like `v0.3.0` publishes them as a release.

Programs learn of a new version from the record, not from GitHub: `server/src/release.json` holds
the newest version's number (a test keeps it the same as the program's own), and `/v1/version`
hands it out. So a release is announced to running programs when the server is next deployed: do
that once the release's downloads are in place.

The record's server is in `server/`; [server/README.md](server/README.md) says how to run one of
your own. The program's settings take any record's address, so nothing ties it to this one.

## Thanks, and the small print

Thera and Turnur connections come from [EVE-Scout](https://www.eve-scout.com/). Last-hour jumps
and kills, sovereignty, faction warfare and incursions come from EVE's public API. DED complex names
and ratings come from the EVE University wiki.

OpenEVE is released under the [MIT licence](LICENSE).

EVE Online and all related names and data are property of Fenris Creations (FC, formerly CCP).
This project is not affiliated with or endorsed by FC.
