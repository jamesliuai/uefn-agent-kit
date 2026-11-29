# uefn-agent-kit

Command-line tools for building Fortnite islands in UEFN (Unreal Editor for Fortnite).

Version 0.1 ships one tool, **`uefn-preflight`**: a read-only release check you run before you push or publish.
It reads a UEFN project folder, prints a PASS / WARN / FAIL table, and exits non-zero when something fails.
It changes nothing: not the project, not the open editor.

```
uefn-preflight 0.1.0: Sample Island (SampleIsland), 2026-11-28 16:35
config: SampleIsland\preflight.toml

STATUS  CHECK                               DETAIL
INFO    devices                             1 Verse device in 1 actor file: sample_device
FAIL    device SampleDevice DebugScreen     saved = 2, Verse default 0 (sample_device.verse:45)
FAIL    device SampleDevice Debug.RunTests  saved = true, Verse default false (sample_device.verse:17)
PASS    devices sample_device               1 placed
PASS    device SampleDevice SeatCount       not saved, so the Verse default 6
PASS    project max_players                 8
PASS    project max_party_size              4
PASS    project split_screen                false (splitscreenDisabled true)
PASS    project title                       "Sample Island"
PASS    verse debug defaults                7 debug options in 2 device classes, 1 debug-named constant: none
                                            defaults to true
PASS    verse banned words                  none in 14 string literals of 2 files
WARN    verse reward words                  "coin*" x1 (sample_ui.verse:5). Rule 1.13 keeps these out of the listing,
                                            loading text and lobby art: check where each one shows
WARN    verse debug markers                 "TODO" x1 (sample_ui.verse:6). Check none of these reaches the screen
PASS    listing landscape thumbnails        2 (1920x1080): art.png, art_logo.png
PASS    listing portrait thumbnails         2 (1440x1920): tall.jpg, tall_logo.jpg
FAIL    listing island name logos           0 of 1 (1440x608) in Listing

RESULT: FAIL (3 failed, 2 warnings, 11 passed, 5 info)
```

(Some INFO rows are left out above. That run is on the test fixture in `tests/fixtures/sample_island`.)

## Install

Python 3.11 or later. There are no dependencies outside the standard library.

```
git clone <this repository>
cd uefn-agent-kit
pip install .
```

Or run it from a clone without installing: `python -m uefn_agent_kit.preflight` with `src` on `PYTHONPATH`.

## Usage

```
uefn-preflight <project-dir>                  # the folder holding the .uefnproject file (or the file itself)
uefn-preflight <project-dir> --live           # also read the open editor (UEFN must be running)
uefn-preflight <project-dir> --config FILE    # settings (default: preflight.toml in the project folder)
uefn-preflight <project-dir> --actors PATH    # check a backup's actor files instead of the level's
uefn-preflight <project-dir> --json           # machine-readable results, for scripts and CI
uefn-preflight <project-dir> --verbose        # list every setting saved away from its default
```

Exit status: `0` when nothing failed, `1` when a check failed, `2` when the project or the config cannot be read.

Every check works without a config file. `preflight.toml` sets expectations (player counts, required values,
word lists, the listing folder); [`examples/preflight.toml`](examples/preflight.toml) documents every option.

## What it checks, and why

### 1. Debug options saved in the level

A setting you change in a Verse device's Details panel is saved in the level and ships to players, and to
Epic's reviewers. One island was rejected under Developer Rule 1.14 ("does not function as intended"): the
reviewer got a trailer-capture debug mode, because it was still switched on in the last build sent to Epic.

UEFN saves a level one file per actor under `Content/__ExternalActors__`. The preflight finds every actor
holding one of the project's Verse devices and decodes the settings saved on it. It reads three places: the
device object, the actor's `ScriptPropertyOverrides` list (a second copy the editor re-applies when Verse is
rebuilt), and the sub-objects of nested config classes (an editable such as `Debug:debug_config`). Each saved
**debug option** is then compared with its default in the project's `.verse` source. An archetype override such
as `debug_config{RunTests := true}` counts as the default, and so does a subclass's `<override>`.

- A setting is a debug option when its name, the name of an editable it sits in, or that editable's class
  matches `debug_names` (default `["debug*"]`, case-insensitive). So `DebugScreen`, `Debug.SkipIntro` and every
  field of a `debug_config` class all count.
- A debug option saved away from its Verse default is a **FAIL**. So is a saved value that cannot be read, and
  an actor file that cannot be read: the preflight never passes what it could not check.
- Other settings saved away from their defaults are listed as INFO, so you can see what the level changes.
- `[devices.require]` pins values a setting must hold in the saved level (`SeatCount = 8`), and
  `[devices.count]` says how many of a device class the level should hold.

The decoder reads the uncooked editor packages UEFN writes (UE 5.4 and later, property tags with complete type
names). Booleans, numbers, strings, names, enums, object references and simple arrays are decoded; structs,
maps and text values are not. It reads Verse `creative_device` actors only: Scene Graph entities and classic
device options are not covered yet.

### 2. The open editor (`--live`)

The saved level is what a fresh session loads, but a push sends what the open editor holds, unsaved edits
included. With `--live`, the preflight asks the editor's MCP server (`http://127.0.0.1:8000/mcp`, served while
UEFN is open) for the current value of every debug option and required setting, and compares them in the same
way. It first checks that the editor has this project loaded, and skips with a WARN if it does not.

The client only lets three read-only tools through: `GetCurrentLevel`, `FindActors` and
`GetDeviceProperties`. Any other tool is refused before a request is sent. It never runs Python in the editor,
and it writes no files (it keeps its session in memory).

The Creator Portal releases the last version you *pushed*, and the preflight cannot see that version. Run the
preflight, fix what it finds, then push a clean session before you submit.

### 3. Project settings (`.uefnproject`)

The preflight reports the matchmaking settings: max players, party size, teams, split screen, join in
progress, queue privacy and the UEFN version. With `[project]` expectations they become PASS or FAIL
(`max_players = 8`, `max_party_size = { max = 8 }`, `split_screen = false`). A party size larger than the
island's player count is a WARN on its own, because a full party could not join.

### 4. Switches in the Verse source

- A debug option, or a debug-named constant, of type `logic` whose default is `true` is a WARN. It is on
  wherever the device is placed, unless someone switches it off.
- `[verse.require]` pins any other declaration: a trace switch (`TraceInput = false`), or the release value of
  a debug option (`DebugStartRound = 0`).

### 5. Words in Verse string literals

Epic's content review reads Verse source. One submission failed on a typing filter's word list, kept as plain
text in a `.verse` file. The review's scanner also judges context unevenly, so every readable word counts. The
preflight lexes every string literal (the text around `{interpolation}`, and literals nested inside it,
skipping comments) and matches three lists against it:

| List | Default | Status | Why |
| --- | --- | --- | --- |
| `banned` | common English profanity, slurs and sexual terms | FAIL | content review, Developer Rules 1.15 |
| `rewards` | `v-buck*`, `battle pass*`, `real money`, `reward*`, `coin*`, `xp`, `afk`, ... | WARN | Rule 1.13: no V-Bucks, Battle Pass, real money or rewards, and no "AFK", "XP", "coin farm" or "coin slide" in the listing, loading text or lobby art |
| `debug_markers` | `TODO`, `FIXME`, `XXX`, `HACK` (capitals only), `lorem ipsum`, `placeholder*`, `asdf*`, `debug` | WARN | leftovers that can reach the screen |

Entries are words (`xp`), prefixes (`coin*`), suffixes (`*coin`) or phrases (`battle pass*`; spaces, hyphens
and underscores match any run of them). Any character that is not a letter is a word boundary, so `+20XP`
matches `xp`. `case:` makes an entry case-sensitive, `re:` makes it a regular expression, and `rot13:` holds it
ROT13-encoded. The built-in banned list is stored that way, so this repository does not carry those words in
plain text, and yours need not either. Matches are shown masked (`s**t`) so a report can be shared.

The project title and description are checked with the same lists. Lists of real names (trivia answers,
credits) hit banned words that are not what they look like. Add those names to `allow`, or set
`banned_severity = "warn"`.

### 6. Listing images and text

Since October 2026 every publish or update needs five listing images: two landscape thumbnails (1920x1080, with
and without the island name), two portrait thumbnails (1440x1920, the same pair), and the island name logo
(1440x608, a transparent PNG). Each image must be 5 MB or less. Point `[listing] images` at the folder that holds
them, and the preflight checks the count of each size, the file size, and that the logo is a PNG with
transparency. The same image saved as PNG and JPEG counts once.

`[listing] text` names your listing drafts. A Markdown section can be named on its own
(`"docs/LISTING.md#Description"`), so that notes elsewhere in the file are not scanned. Banned words and
Rule 1.13 wording in listing text are a FAIL.

## What it does not do

- It does not replace Epic's review. Word lists cannot judge context, and the Developer Rules change, so
  re-read them before you rely on a rule number here (these were checked against the April 29, 2026 version).
- It cannot see what you last pushed to Epic.
- It does not compile Verse. The source reader understands enough of the language to find classes, fields,
  defaults, string literals and comments.

## Development

```
pip install -e .[test]
pytest
```

The tests build small synthetic packages (`tests/package_builder.py` writes the same layout UEFN saves), so the
repository holds no game data. `tests/fixtures/sample_island` is a tiny project with Verse source and a
`preflight.toml`.

## Roadmap

`uefn-agent-kit` is meant to grow into three tools that share one repository:

1. **`uefn-preflight`** (this release): the read-only release check.
2. **A dev-loop CLI over the editor's MCP server**: compile Verse and print diagnostics, push changes and
   confirm the session loaded them, start and stop a session, follow the Verse log with a cursor, capture the
   client window, and dismiss the modal dialogs that block the editor.
3. **`verse-map`**: a compact symbol index of a project's Verse files (classes, fields, functions, and where
   each is used), so tools and coding agents can look a symbol up instead of reading whole files.

Ideas for the preflight itself: Scene Graph entities and prefabs, classic device options, and a saved baseline
of debug defaults to compare against.

## License

MIT. See [LICENSE](LICENSE).

This project is not affiliated with, sponsored by or endorsed by Epic Games, Inc. Fortnite, UEFN and Unreal
Engine are trademarks or registered trademarks of Epic Games, Inc.
