---
name: embr
description: Flash ESP32 firmware and manage the firmware library of Embr, a portable ESP flashing tool, from the command line. Use when the user asks to flash, identify, check, read or erase an ESP board, to look up firmware, build versions or past flashes kept in Embr, to back up a build into Embr, or to organize the firmware library.
---

# Embr

Embr keeps a library of ESP firmware (fixed files, or ESP-IDF and PlatformIO builds it follows) and flashes it with esptool. You drive it through its command line.

- Embr folder: `{{EMBR_DIR}}`
- Command line: `"{{EMBR_CLI}}"` (always quote the path)
- This file was written for Embr `{{EMBR_VERSION}}`.
- Skill version: 0.2.0 (set by the Embr authors; changes only when the text of this skill changes).

Embr is portable: each copy of the folder has its own data. This skill belongs to the copy above.

## How to call it

- Learn a command from its help: `"{{EMBR_CLI}}" <command> --help`. This file does not repeat the help.
- Always add `--json`. stdout is then one object: `{"status", "data", "error"}`. Progress goes to stderr; do not parse it.
- A firmware is named by its ID, by `PROJECT/GROUP/NAME`, or by `--build-dir` (the build folder it follows). Use `list` to find it. Names ignore case. In later commands prefer the ID: a rename or a move changes the path.
- Board work needs `--port`. Use `ports` to find the port. Ports described as Bluetooth are not boards. When the port is not obvious, `identify` the candidates: ports that report the same MAC are one board connected twice (use either). Ask the user when more than one board could be meant. Identify only the candidate ports: a board on a native USB port (connection `usb_serial_jtag` in `ports`) stays in download mode after `identify` until it is reset or flashed. Tell the user when you left a board that way.

## Usual flow

1. The user builds the project (or you build it, if asked).
2. `check FW --json`: is the build ready? Look at `data.state` and `data.flashable`. When it is not flashable, do not run `flash`: handle the state as the error of the same name below (`needs_confirmation`, `not_flashable`).
3. `flash FW --port PORT --json`. It identifies and checks the board itself, so a port the user named needs no `identify` first; use `identify` to choose between ports, or when you need the chip, MAC or flash size.
4. Report what `data` says: what was written, to which board, and the record ID. Entries marked `skipped` were already on the board with the same content and were not written again; say so.
5. To keep this build, `snapshot FW --json` (see Backups).

"The build" means the current build. Flash a stored version (`versions FW --json`, then `flash FW --version N`) only when the user asks for an earlier build. When the user names a git commit, use `flash FW --commit HASH`: it picks the version made from that commit. Several versions can come from one commit; on `ambiguous`, show the user `error.candidates` (number, `git_dirty`, time, note) and let them choose, then use `--version N`.

## Exit codes and errors

| Exit | `status` | What to do |
| --- | --- | --- |
| 0 | `ok` | Done. |
| 1 | `failed` | The job failed. Report `error.message`. Retry once only when the user agrees. |
| 2 | `usage` | Fix the command. For `not_found` and `ambiguous`, pick from `error.candidates` or ask the user. |
| 3 | `refused` | Embr refused on purpose. Do not retry and do not change options to get around it. Report `error.message`. |
| 4 | `cancelled` | Interrupted. |

Some `error.code` values need more than that:

- `needs_confirmation`: the build changed in a way the user must confirm. Ask the user to review and confirm the changes in the Embr window, then run the command again.
- `not_flashable`: the build is being written, incomplete, for another target, or has missing files (`error.state`). Wait for the build to finish or ask the user.
- `refused` with `error.checks`: the board does not fit the firmware (chip, revision, security, flash size). Tell the user which check failed.
- `port_busy`: another Embr process (the window or another command line) is using the port. Tell the user and wait until it has finished. Do not retry in a loop. A busy port cannot be identified either: do not guess which board is on it; tell the user which ports were busy.
- `failed` while opening the port (access denied, port busy): usually a serial monitor has the port open. Ask the user to close it.
- `version_mismatch`: the data was written by another Embr version. Ask the user to open the Embr window once.
- `backup_abandoned`: another Embr process removed a file the backup reused. Run `snapshot` again.
- `firmware_busy`: an Embr process is flashing that firmware (`error.port`). Wait until the flash has finished, then run the command again. Do not retry in a loop.
- `exists`: the output file is there already. Ask the user before adding `--force`.
- `already_tracked`: Embr follows that build already, as `error.firmware`. Use that firmware.

## Rules

- Never erase the whole flash (`erase`, or `--erase-all` when flashing) unless the user asked for it. `flash` erases only with `--erase-all`: the firmware's own erase setting that `show` reports applies in the window.
- Do not change files in the Embr folder yourself; use the command line.
- Before anything that deletes, show the user what will be deleted and wait for their consent: run the command with `--dry-run` first, show its result, and add `--yes` only after the user agreed.
- Before renaming several things, show the user a table of old and new names first. Afterwards, check the result with `list`.

## Backups

`snapshot FW --json` stores the current build as a numbered version (nothing new when the content is unchanged). Before a snapshot, either ask the user for a note, or write a one-line note from the project's progress (the latest commit message, the change just made) and pass it with `--note`. Tell the user which note you used.

When `data.created` is false, the build equals an existing version (`data.version`): nothing was stored. The note was saved only if that version had none (`data.version.note` shows its note), and `--pin` pinned it. Tell the user so, with that version's number.

## More board work

- `records --json`: past flashes, erases and reads, newest first. Filter with `--firmware`, `--port` or `--mac`.
- `read --port PORT --all -o FILE --json` reads the whole flash into a file. Add `--import --project P` to keep the content in the library as a firmware, for example as a backup before an erase.
- `erase --port PORT --all --yes --json` erases the whole flash (see Rules).
- `merge FW -o FILE --json` writes the firmware as one image file, for other tools.
- `import --build-dir PATH --json` makes Embr follow a build it does not know yet. For ESP-IDF, PATH is the project's `build` folder; for PlatformIO, the project folder with `--env E`. Add `--project P` (and `--group G`) to place it; missing ones are created.

## Organizing the library

Projects hold groups; groups hold firmware; a firmware keeps numbered build versions and a list of entries (files and their flash addresses).

- Projects: `project new NAME --json`, `project rename P NEW --json`, `project notes P TEXT --json`, `project delete P --dry-run --json`.
- Groups: `group add P NAME --json`, `group rename P OLD NEW --json`, `group remove P NAME --dry-run --json` (its firmware stay in the project, ungrouped).
- Firmware: `firmware rename FW NEW --json`, `firmware notes FW TEXT --json`, `firmware tags FW --set A,B --json`, `firmware move FW --project P --group G --json` (or `--standalone`), `firmware delete FW --dry-run --json`.
- Build versions: `build-version rename FW N NAME`, `build-version note FW N TEXT`, `build-version pin FW N` (`--off` to unpin; the automatic clean-up keeps pinned versions), `build-version delete FW N --dry-run`. Each takes `--commit HASH` in place of N. Add `--json` as everywhere.
- Entries: `entry list FW --json` gives each entry's ID. `entry address FW ENTRY ADDR --json` (`auto` restores the detected address), `entry enable FW ENTRY --json`, `entry disable FW ENTRY --json`, `entry note FW ENTRY TEXT --json`. ENTRY is the ID or the file name. Entries cannot be added or removed here.

A name that is taken gets a suffix: read the name actually given from the output. An empty TEXT clears a note. Deleting a project that has firmware also needs `--keep-firmware`, which keeps those firmware and their versions as standalone firmware, or `--with-firmware`, which deletes them; use `--with-firmware` only when the user agreed to that.

## Your notes

Keep what you learn about this user's setup in `NOTES.md` next to this file (create it when you first need it): for example which port a board is usually on, naming rules the user wants, or how they like backup notes written. Read it before working with Embr, and update it when the user tells you something worth remembering. Keep it short and factual. Never write passwords or keys into it.

`NOTES.md` belongs to you, not to Embr: `skill show` never writes it, so it survives when this file is regenerated.

## Keeping this file current

- If `{{EMBR_CLI}}` no longer exists, do not search the disk. Ask the user where Embr is now, run `skill show` there and save its output over this file.
- If `version --json` reports a newer Embr than `{{EMBR_VERSION}}`, run `"{{EMBR_CLI}}" skill show` and save its output over this file.
- Regenerating replaces this file only; keep `NOTES.md` as it is.
