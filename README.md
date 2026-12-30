# Icon Manager

Assigns Windows folder icons from rules. You keep a library of `.ico` files,
each with a `.json` next to it describing which folders it belongs to, and
the tool walks your search folders and writes the matching `desktop.ini`.

Windows only: the icon is applied by writing `desktop.ini` and marking files
with `attrib`. Everything except those `attrib` calls runs anywhere, which is
what makes the test suite portable.

## Installation

```bash
git clone https://github.com/eraschle/icons_manager
cd icons_manager
uv sync --extra tui          # without --extra tui: the command line only
uv run icon-manager --tui    # or: uv run python -m icon_manager --tui
```

`icon-manager` and `python -m icon_manager` are the same program. To have the
command everywhere: `uv tool install '.[tui]'`.

## Usage

```bash
python -m icon_manager --library --create   # create a config for every new icon
python -m icon_manager --library --update   # refresh configs from the template
python -m icon_manager --library --archive  # move icons without rules to __archive__
python -m icon_manager --library --delete   # delete the configs (icons stay)

python -m icon_manager --content --create     # apply icons to matching folders
python -m icon_manager --content --re-create  # restore desktop.ini lost to OneDrive
python -m icon_manager --content --delete     # remove what this tool wrote

python -m icon_manager --check                # report config problems, change nothing
python -m icon_manager --content --create --dry-run   # report what it would write
```

`--dry-run` (`-n`) combines with any option and changes nothing:

```
[holdrio] Added Icons to Folders: 3 copy, 3 icon, 1 skip
    icon     C:\workspace\myproject  icon projekt
    copy     C:\workspace\myproject\__icon__\projekt.ico  from …\Icons\projekt.ico
    icon     C:\workspace\myproject\docs  icon docs
    skip     C:\workspace\docs  a desktop.ini this tool did not write
```

Each preview is produced by the same code that would carry the work out —
the same `can_execute`, the same three-way `copy_icon` decision — so it
cannot drift from the real run. Every writing option has one, which
`tests/test_cli_behaviour.py` asserts: a dry run that silently skipped an
option would be worse than none.

`--check` reads every configuration file and the icon library and reports
what is wrong, with the file and the key it came from:

```
ERROR   gut.json [config.order]: has to be a whole number, got 'five'
ERROR   gut.json [config.name.rules[1].operator]: 'beides' is not an operator; use one of: all, any
WARNING gut.json [config.name.rules[0].equals]: 'docs' is a single value; write ["docs"] so it is
                                                not read as one value per letter
WARNING waise.ico []: has no .json beside it, so it is never applied
```

It collects everything rather than stopping at the first problem, writes
nothing, and exits non-zero if any ERROR would stop a real run. Warnings are
things that work but are almost certainly not what was meant.

`--library` works on the icon library, `--content` on the searched folders.
Short forms: `-l`, `-c`, `-a` (create), `-r` (re-create), `-u`, `-d`,
`-v` (archive).

### The terminal interface

```bash
uv sync --extra tui            # textual, needed only for this
uv run icon-manager --tui      # or: python -m icon_manager.tui
```

```
 Operations            │ Configuration
 ┌─────────────────┐   │  Severity  File             Where  Problem
 │  Apply icons    │   │  warning   ohne_regeln.ico         has no .json beside it
 ├─────────────────┤   │
 │  Re-apply icons │   │ Preview — Apply icons
 ├─────────────────┤   │  What  Path                              Detail
 │  Remove icons   │   │  icon  C:\workspace\myproject            icon projekt
 ├─────────────────┤   │  copy  …\myproject\__icon__\projekt.ico  from …\Icons\…
 │  Create configs │   │  icon  C:\workspace\myproject\docs       icon docs
 └─────────────────┘   │  skip  C:\workspace\docs                 a desktop.ini this
 ─────────────────────── │                                          tool did not write
 │ Run previewed   │   │ ████████████░░░░░░░░
 │ Cancel          │   │ Ready — holdrio.config
                       │ Apply icons would make 7 change(s) — nothing written yet
 q Quit  x Run previewed  r Reload config  c Cancel run
```

Pressing an operation **previews** it; `Run previewed` carries that same
operation out. Nothing is written until the second press, which is the whole
reason the preview exists.

By keyboard: Tab to an operation, Enter to preview it, `x` to run it. Enter
twice only previews twice. Every preview reads the icon library again, so an
edited rule counts at once; `r` is needed only after changing a user config.
Leaving with `q` during a run stops it after the folder in progress.

The interface is an adapter, not a second implementation. It reaches the
application through six things and nothing else:

| It needs | It uses |
|---|---|
| what is wrong with the configuration | `ConfigProblem`, the list `--check` prints |
| what an operation would do | `Plan` |
| what it did | `Result` |
| how far it has got | `ProgressSink` |
| whether to stop | `Cancellation` |
| the questions loading a config raises | `UserPrompt` |

`icon_manager/tui/` imports no controller, action or crawler, which
`tests/test_tui_behaviour.py` pins down along with the contract between the
two buttons: a preview leaves the tree byte-identical, running writes.

Textual is an **optional** dependency. Without it the command line is
unaffected and `--tui` says what to install rather than failing on an import.

## How a folder gets its icon

```
app_config.config ──> user config(s) ──> search folders
                                    └──> icon library

  crawler          walks each search folder into a Folder tree
     │
  filters          drops excluded / project folders and exclude-rule matches
     │
  rule matching    first IconSetting whose rules allow the folder wins
     │
  DesktopIniCreator  writes desktop.ini (+ copies the icon when configured)
```

A `desktop.ini` written here always contains `IconManager=1`. That marker is
the safety mechanism: the tool refuses to overwrite or delete a `desktop.ini`
without it, so files written by Windows or other programs are left alone.
Icon files are deleted only from `__icon__` folders, never by name elsewhere:
the library itself may lie inside a search folder.

The file is written as ASCII, or as UTF-16 with a byte order mark when the
icon path needs it (an umlaut, for example); Windows would read UTF-8 as the
ANSI code page. Links and junctions are not followed, and a folder that can
not be read is skipped with a warning.

## Configuration

Config files live in one folder, by default `%APPDATA%/Icon-Manager` (without
`APPDATA`: `$XDG_CONFIG_HOME/Icon-Manager` or `~/.config/Icon-Manager`), and are
created from templates in `icon_manager/resources/` on first run.

### `app_config.config`

```json
{
  "user_configs": "C:\\Users\\me\\AppData\\Roaming\\Icon-Manager",
  "before_or_after": ["_", "-"]
}
```

`before_or_after` are affixes a folder name may carry around a rule value, so
a rule for `docs` can also match `_docs` or `docs-`. A rule opts in with
`"before_or_after": true`.

### A user config, e.g. `me.config`

```json
{
  "config": {
    "icons_path": "%OneDriveConsumer%\\Bilder\\Icons",
    "search_folders": [{ "path": "C:\\workspace", "copy_icon": true }],
    "code_folders": [".git", ".venv"],
    "exclude_folders": ["__pycache__", "obj"],
    "project_depth": 1,
    "before_or_after": [],
    "copy_icon": true
  }
}
```

- `icons_path` – the icon library
- `search_folders` – where to apply icons; `copy_icon` overrides the global one
- `code_folders` – folder names that mark their **parent** as a code project
- `exclude_folders` – folder names that get no icon and are never searched
- `project_depth` – how deep to look inside a project (see below)
- `copy_icon` – copy the icon into a hidden `__icon__` folder next to
  `desktop.ini` instead of referencing the library. A copied icon is
  referenced relative to the folder, so it survives the folder being moved.

Paths may use `%VARIABLE%`; unset variables are left as-is.

### How far the search goes

Every crawled folder gets exactly one of three outcomes:

| | icon? | children searched? | when |
| --- | --- | --- | --- |
| **skip** | no | no | name is in `exclude_folders` or `code_folders`, or an exclude rule says so |
| **leaf** | yes | no | `project_depth` is used up, or an exclude rule says so |
| **search** | yes | yes | everything else |

A folder is a *project* when it **contains** one of the `code_folders`, and a
project is searched `project_depth` levels deep:

```
workspace/              search
  myproject/            search   <- contains .git, so a project
    .git/               skip
    docs/               leaf     <- depth 1 reaches here
      api/              not looked at
    src/                leaf
  plain/                search   <- no marker, so searched all the way
    child/              search
      grandchild/       search
```

`project_depth: 0` makes the project itself a leaf: an icon on `myproject`
and nothing below it. The default is 1, which is what lets `docs` inside a
project still get an icon.

Note that "may get an icon" is not "gets one" — the icon rules still decide.
The outcome above only controls which folders are offered to them.

The decision happens **inside** the walk, so a folder that is skipped is
never read. It used to run on the finished tree, which meant the skip lists
and `project_depth` saved no I/O at all: a `node_modules` was crawled in
full and then thrown away. On a tree of 6756 folders with twelve projects,
the crawler now issues 37 directory reads instead of 6757.

A rule that inspects folder contents (`contains_file`, `contains_folder`)
reports how deep it needs to look, and the crawler reads that far even below
a leaf — pruning changes what the walk costs, not what a rule can see.

Two things are deliberately separate, and conflating them is the easiest way
to get lost here: `order` in an icon config decides **which** icon a folder
gets when several match, and the table above decides **whether** the search
continues below it. A rule cannot say "and stop here"; that is a property of
the folder, not of the rule.

### An icon config, e.g. `docs.json` beside `docs.ico`

```json
{
  "config": {
    "order": 5,
    "name": { "operator": "any", "rules": [{ "equals": ["docs", "documentation"] }] }
  }
}
```

A section per folder attribute — `name`, `path`, `parent_name`, `parent_path` —
each with a list of rules. `order` is the tie breaker when several icons match
(lower wins). `copy_icon` here overrides both the search folder and the user
config.

#### Rules

| Rule | Matches when the attribute |
| --- | --- |
| `equals` / `not_equals` | is (not) one of the values |
| `starts_with` / `ends_with` / `start_or_ends_with` | begins/ends with a value |
| `contains` / `not_contains` | (does not) contain a value |
| `contains_file` / `not_contains_file` | folder (does not) hold a file with that extension |
| `contains_folder` / `not_contains_folder` | folder (does not) hold a subfolder with that name |
| `chained` | a nested list of rules, combined by `operator` |

Per-rule options: `operator` (`any`/`all`), `case_sensitive` (default false),
`before_or_after` plus optional `before_or_after_values`, and `level` for the
`contains_file`/`contains_folder` search depth (default 1).

`operator` appears at three levels and always means the same thing: `any`
requires one child to match, `all` requires every child. On a rule it applies
to the rule's values, on an attribute section to its rules, and on the config
to its sections.

### `excluded_rules.config`

The same rule sections, but a list of them, and each may carry an `action`:

```json
{
  "config": [
    { "action": "skip", "name": { "rules": [{ "equals": ["node_modules"] }] } },
    { "action": "leaf", "name": { "rules": [{ "equals": ["backup", "archive"] }] } }
  ]
}
```

- `skip` (the default) — no icon, nothing below it is searched
- `leaf` — the folder may still get an icon, nothing below it is searched

The first section matching a folder decides, in the order they are written,
so two sections disagreeing is resolved by where they sit rather than
silently.

A section matching on `parent_name` or `parent_path` matches a folder's
*children*, so `{"parent_name": {"rules": [{"equals": ["backup"]}]}}` with
the default `skip` gives `backup` an icon and leaves everything under it
alone — the same result as `leaf` on `backup` itself. Both idioms work;
`leaf` is the one that says what it means.

`TestTheThreeOutcomes` and `TestExcludeRuleActions` in
`tests/test_apply_icons_behaviour.py` pin all of this.

## Architecture

The packages form a layered DAG — every arrow points down, and nothing
imports a package above it:

```
  tui/               the terminal interface: only ports and value types
      │
  services/          ConfigService (one user config), IconsAppService (fan-out)
      │
  content/           what lands on disk: desktop.ini, __icon__, icon files
      │
  library/           the icon library: icons paired with their rules
      │
  crawler/  config/  walking and filtering folders / reading the config files
      │
  rules/             the rule engine; factory/ builds it from config dicts
      │
  data/              reading and writing JSON and line-based text files
      │
  interfaces/        the shared abstractions: paths, actions, builders
      │
  helpers/           no project imports at all: strings, logging, env, resources

  __main__.py        CLI: parse options, dispatch to the service

  problems.py        ConfigProblem, read by rules/ and validation/
  plan.py            Plan and Result, read by everything that writes
  validation/        checks raw JSON against what the factories accept
```

Keeping that direction is a constraint worth checking when adding code. It
was broken in both directions before: `interfaces` imported `library` and
`config`, `data` imported `content`, and `helpers` imported `config` —
always because a lower layer took a whole domain object when it needed one
field off it. An `Action` takes the config's name, not the `UserConfig`; the
line-based source is typed to `FileModel`, not to `DesktopIniFile`; the
resource locator answers where a template is, and the caller decides which
path model to wrap it in.

Three ideas carry most of the design:

**One matcher abstraction.** `rules.base.FolderMatcher` has `is_allowed`,
`is_empty`, `clean_empty` and `setup_rules`. A single rule, a group of rules
for one attribute, an icon config's rule set and the exclude manager all
satisfy it, so composing them is a plain Composite and a caller only ever
needs `is_allowed`.

**Two path representations, on purpose.** `Node`/`File`/`Folder` are
dataclasses holding a crawl result — cheap, with a parent link, and the rules
match against them. `PathModel`/`FileModel`/`FolderModel` wrap a single path
with the operations that touch the disk. The crawler produces the first, the
content controllers act through the second.

**Every operation says what it did.** An operation returns a `Result`: one
`AppliedChange` per path, each `done`, `failed` or `skipped`, with the
reason. The command line prints the counts and lists the failures, and exits
non-zero if there were any. They returned `None` before, so the failures
reached only the log — and the counts in that log were attempts, not
successes.

**Progress and cancellation are interfaces too.** `interfaces/progress.py`
has `ProgressSink` (how far it has got) and `Cancellation` (whether to
stop), separately: an action knows it has 3980 entries, the crawler cannot
know how many folders there are without walking them, and both have to be
able to stop. The defaults do nothing, so nothing has to pass either. A
cancelled run returns what it managed rather than raising — on the command
line, Ctrl+C sets the flag and the run finishes the folder it is on. `-n`
and the crawl both honour it, which matters because the crawl is the long
phase before anything is written.

**The questions are an interface, not an `input()` call.** Loading a
configuration can run into three things it cannot decide: where the user
configs live, whether to look somewhere else, and what to call a new one.
`interfaces/prompt.py` states them as `UserPrompt` and the caller decides
who answers — `ConsolePrompt` on the command line, `NoPrompt` for `--check`
and anything else without a terminal, `ScriptedPrompt` in tests, a dialog
later. They used to be `input()` calls inside `AppConfigFactory`, so reading
a configuration file was something only a terminal could do.

**Per-configuration state stays per configuration.** Builders are
constructed in `__init__` rather than as default argument values, and the
excluded/project folder names travel in `FilterOptions`. Both were shared
before, which made one user config's rules apply to another's folders.

## Development

```bash
uv sync --all-groups --extra tui   # --extra tui, or the interface tests skip
uv run pytest
uv run pytest --cov=icon_manager
uv run ruff check icon_manager tests
uv run ruff format icon_manager tests
uv run pyright
```

`.github/workflows/ci.yml` runs exactly those five on every push and pull
request. It installs the `tui` extra on purpose: without it the interface
tests skip and the job would still report green.

The tests drive the real code against a real directory tree under `tmp_path`;
`tests/conftest.py` has the helpers for building a library and a folder tree.
Prefer adding to a `*_behaviour.py` file over asserting on internal calls —
the previous suite verified collaborators with mocks and stayed green while
the tool did not apply a single icon.

### Failures are reported, not logged

Every write says whether it worked. `DesktopIniController.write` attempts all
four steps for a folder and then raises `FolderIconError` naming the ones that
failed, so the `Action` above it records `Outcome.FAILED` and moves on to the
next folder. `PathModel.remove` lets its `OSError` through for the same
reason.

Both used to log and return normally, which meant a `Result` could report
`done` for a folder where nothing had been written. The resilience that
swallowing provided is kept — every step still runs, and one bad folder does
not stop the rest — but the counts now answer "how many folders have their
icon" rather than "how many were attempted".

`TestAFailureBelowTheAction` in `tests/test_result_behaviour.py` pins this
down; all seven of its tests fail against the previous behaviour.
