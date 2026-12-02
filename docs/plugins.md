# Plugins

A plugin is a small service **you run yourself**. The program asks it about each system you enter
and shows its answer as a few lines in the panels. It talks to your service directly over your own
connection.

- Nothing a plugin returns is ever sent to the public record.
- The public record's servers never see the plugin, the question or the answer.
- There is no plugin code inside the program. A plugin is only an address the program is told about.

## Where you list them

One file, `plugins.json`, in the program's settings folder (next to `config.json`):

| | |
|---|---|
| macOS | `~/.config/openeve/plugins.json` |
| Windows | `%APPDATA%\OpenEVE\plugins.json` |

```json
[
  {
    "name": "Kill values",
    "lines": "http://127.0.0.1:8765/lines?system={system}&character={character}"
  }
]
```

`{system}`, `{destination}` and `{character}` are filled in by the program, percent-encoded. Restart
the program after changing the file.

## What the program asks

When the pilot the HUD is attached to arrives in a system, the program sends one request:

```
GET http://127.0.0.1:8765/lines?system=Amarr&character=Test%20Pilot
```

It asks again 15 seconds later (a service may need a moment to look something up), and then every
five minutes while the pilot stays.

## What your service answers

JSON, with one list of lines per panel it has something to say about:

```json
{
  "system": [
    { "text": "2 kills last hour (493m)", "tone": "danger" },
    { "text": "last here 3 days ago" }
  ],
  "offices": [
    { "text": "Amarr VIII: your corp pays 5% here" }
  ]
}
```

Panel names: `system`, `offices`, `structures`, `thera`, `wormhole`, `map`, `chain`. Leave a panel
out when there is nothing to say; answer `{}` when there is nothing at all.

The lines appear in a marked slot under the panel's own content:

```
Amarr  1.0                                        ●
Domain · Throne Worlds · 318 in Local (1 min ago)
2 kills last hour · 2,705 jumps · 524 NPC kills
3 customs offices · 2 structures on record · visit 19
▸ 2 kills last hour (493m)                            <- from your plugin, on this machine only
▸ last here 3 days ago
[Ashab 1.0] [Kor-Azor Prime 0.9] [Sarum Prime 1.0]
```

## Limits

So a plugin cannot take a panel over, and a broken one cannot hold anything up:

| | |
|---|---|
| Lines | at most 3 per panel per plugin |
| Length | 80 characters a line; longer is cut |
| Content | plain text only: no markup, no links |
| Tone | `plain`, `good`, `warn` or `danger`; anything else is shown plain |
| Time | an answer slower than 3 seconds is dropped |
| Shape | anything not in the shape above is dropped silently |

## Rules the program keeps

1. **One way only.** The program reads from a plugin. It never sends a plugin's answer anywhere
   else, and never puts it in a report to the public record.
2. **What a plugin is told:** the system, the destination and the character name, and only because
   you listed the plugin yourself. The public record is never told the character name.
3. **Where a plugin may live:** `https` anywhere; plain `http` only on this computer or the local
   network.
4. **No reach into the game.** A plugin gets no way to send the client a key press or a click, and
   nothing from the client's memory.
5. **Yours to trust.** The program does not vet plugins. Only list services you run or trust.

## Writing one

- A complete example in one file, with nothing to install:
  [examples/plugin_example.py](examples/plugin_example.py)
- Instructions to hand to an AI assistant, so it can write one for your own data:
  [plugin-prompt.md](plugin-prompt.md)

## Not built yet

**Panel plugins:** a whole web page of yours shown as one more panel, reloaded when you jump. The
design is to add a `"panel": {"title", "url", "size"}` entry beside `"lines"`.
