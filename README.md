# paclog

Read `/var/log/pacman.log` from the command line and answer the questions you actually ask after an update: what changed, which packages change most often, and what happened recently.

Standard library only, no dependencies.

## Why

`pacman.log` is a plain text file with one line per package action. Grepping it works until you want counts, a date filter, or "which package do I upgrade most often". `paclog` parses it once and gives you those answers, in text or JSON.

## Install

```bash
git clone https://github.com/ammar-root/paclog.git
cd paclog
install -Dm755 paclog.py ~/.local/bin/paclog
```

## Usage

```bash
# counts, unique packages, and the time span of the log
paclog summary

# the packages with the most changes
paclog top --limit 10
paclog top --action upgraded --limit 5

# the most recent changes
paclog recent --limit 15

# only a period
paclog --since 2024-05-01 summary
paclog --since 2024-05-01 top --limit 5

# machine-readable output for scripts and status bars
paclog summary --json
paclog top --json
paclog recent --json
```

Read a different file with `--log /path/to/pacman.log`.

Example:

```
$ paclog top --limit 3
    7  glibc
    3  python
    2  linux
```

```
$ paclog recent --limit 2
2024-05-03 08:00  upgraded   glibc  2.39-3 -> 2.39-4
2024-05-03 08:00  installed  linux-firmware  20240409.1addd7dc-1
```

## How it parses

Each line is matched as `[timestamp] [SECTION] message`. Only `[ALPM]` lines are used, and only the three package actions:

- `upgraded name (old -> new)`
- `installed name (version)`
- `removed name (version)`

Transaction markers, pacman's own messages, warnings and anything else in the file are skipped, so a malformed or half-written log still parses.

## Tests

```bash
python3 -m unittest -v
```

23 tests cover the parser (including noise lines and a broken timestamp), the summary, ranking, date filtering, and every CLI command including its exit codes.

## Requirements

Python 3.9 or newer. Any system with a pacman-style log file; the default path is Arch's `/var/log/pacman.log`.

## License

MIT. See [LICENSE](LICENSE).
