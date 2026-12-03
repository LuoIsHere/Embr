# Installing the Embr skill

Do these steps in the Embr folder (the folder that holds this `skills` folder and the Embr programs).

0. Ask the user whether they used an earlier copy of Embr in another folder. If not, go on with step 1. If so, ask where it is (do not search the disk) and move its data here first:
   - Ask the user to close every Embr window, and make sure no Embr command line is running, in both folders.
   - If this folder already has a `data` folder with content, stop and ask the user: it has been used already, and copying would replace that data.
   - Copy `data`, `logs` and `settings.ini` from the earlier folder into this folder. Copy, do not move: the earlier folder stays as it was, as a backup.
   - Ask the user to open the Embr window of this folder once. It upgrades the copied data for this version (the command line does not, and reports `version_mismatch` until then). Tell the user that the earlier Embr cannot open the upgraded copy, while its own folder still works as before.
   - After the steps below, run `list --json` and show the user that their projects and firmware are there.
1. Run the Embr command line with `skill show`:
   - Windows: `"<Embr folder>/embr-cli.exe" skill show`
   - The output is the finished skill, with this folder's paths and version filled in.
2. Save the output as `embr/SKILL.md` in your skill folder, unchanged on a first install:
   - Claude Code: `~/.claude/skills/embr/SKILL.md` (for all projects), or `.claude/skills/embr/SKILL.md` in a project.
   - Other agents: where that agent keeps its skills.
   - Leave an existing `embr/NOTES.md` as it is.
   - If `embr/SKILL.md` already exists (an earlier install, which the user may have edited), do not just replace it. Compare it with the new output:
     - The Embr folder, the command line path and the Embr version are expected to differ; take the new values.
     - Same "Skill version" line: the text of the skill did not change, so any other difference is the user's own edit. Keep those edits in the new file.
     - Different "Skill version": a difference may be a change by the Embr authors or an edit by the user. Show the user each part that differs and let them choose what to keep; where they do not choose, take the new text.
     - Tell the user what changed.
3. Check it: run `version --json` with the command line path written in the saved SKILL.md (`"<command line>" version --json`). The `embr` version in the output must equal the version written in SKILL.md.
4. Tell the user where you saved the skill.

Notes:

- Embr is portable. The skill points at this copy of Embr; another copy has its own data and needs its own `skill show`.
- Do not copy `skills/embr/SKILL.md` from the Embr folder directly: it is a template with placeholders.
- Embr writes nothing outside its own folder; saving the skill is your step.
