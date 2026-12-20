# What makes a skill cheap to run

Researched on 2026-12-20 for skillcheck's efficiency checks. "Verified" means read at the source. Everything a page,
paper or post says is its own claim unless it was measured here.

## Where a skill costs tokens

| When | What is loaded | Who pays |
|---|---|---|
| Every session | Its name and description, in one shared list | Every chat, used or not |
| Each use | The whole body of SKILL.md, which then stays in the chat for every later turn | Each chat that uses it |
| On demand | Reference files it tells Claude to read, and the output of its scripts | Only when read |

## Facts from Claude Code's own documentation (verified)

Source: <https://code.claude.com/docs/en/skills>

* `description` and `when_to_use` together are cut at **1,536 characters** in the list.
* The whole list has a budget of **1% of the model's context window**. Every name is always listed. When the list is
  full, descriptions are dropped, starting with the skills used least. Without its description, a skill is hard for
  Claude to pick.
* `disable-model-invocation: true` takes a skill out of the list, so it costs nothing until someone types its name.
* A loaded body stays in the chat. Loading the same text again adds only a short note; if its arguments or an
  inserted command's output changed, the whole body is added again.
* After a long chat is summarised, only the **first 5,000 tokens** of each used skill are kept, and 25,000 for all of
  them. The most important instructions belong at the top.
* `context: fork` runs a skill in a separate chat, so only its result comes back.
* `/doctor` and `/skill-doctor` report list cost and unused skills, in the terminal only.

## Facts from the authoring guides (verified)

Sources: <https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices>,
<https://agentskills.io/specification>, <https://agentskills.io/skill-creation/best-practices>,
<https://agentskills.io/skill-creation/using-scripts>

* Body under **500 lines** and **5,000 tokens**; name and description about 100 tokens.
* Link every reference file from SKILL.md itself. Claude may only skim a file it reaches through another file.
* A reference file over **100 lines** needs a table of contents, so a partial read still shows what is in it.
* Say *when* to read each file: "read X if the API returns an error", not "see references/".
* Run scripts rather than reading them: only their output costs tokens.
* Leave out what Claude already knows.

## Measured evidence

**SkillReducer**, 55,315 public skills (<https://arxiv.org/abs/2603.29919>):

* 26.4% have no description.
* In a sample of 90 skills, 38.5% of the body was instructions. The rest was background (40.7%), examples (12.9%),
  templates (7.6%) and repeats (0.3%). A model did the sorting, so treat the split as approximate.
* Cutting bodies by 39% did not hurt results; quality rose 2.8%.
* Removing text that a reference file repeats from the body was the **safest** saving: no loss at all in their test.

**138,000 SKILL.md files** (<https://arxiv.org/html/2608.08453v1>), share of skills affected:

| Guideline | Affected |
|---|---|
| Put "when to use" in the description, not the body | 5.2% |
| Keep the description under 250 characters, main use first | 14.3% |
| Don't repeat the name as the top heading | 44.3% |
| Body under 500 lines | 10.4% |
| Move code (over 60% of the body) and examples (over 8 blocks) out | 37.0% |
| Remove install steps, changelogs, licences and TODOs | 16.8% |

## From the community

* Reddit, <https://www.reddit.com/r/claudeskills/comments/1yi9dxk/>: someone with about 36 skills hides the ones they
  only start by hand, and finds that overlapping descriptions cause more wrong picks than the number of skills does.
* Reddit, <https://www.reddit.com/r/ClaudeCode/comments/1yhcvv9/>: a literal `$1` in SKILL.md is replaced by an
  argument. This is about correctness, not cost, so no efficiency check covers it.
* YouTube, <https://www.youtube.com/watch?v=r8u3DJXo65I>: same two ideas, a tighter header and files read on demand.
  It claims "up to 67%" less. Only the opening was read.
* Existing linters (askl, skilldoctor, skillsaw) check size, list budget, tables of contents and nested references.
  askl's rule names match the official guidance above. Nothing was installed: these rules need no new tool.

**Not relied on**

* A blog post that measured five skills at 18% of a session's tokens. Its own numbers (84 turns, about 60 tokens each)
  come to roughly 1%.
* An open bug report that skills load in full at startup (anthropics/claude-code #14882). Claude Code's own log of the
  list on this computer shows names and descriptions only.

## Measured on this computer

Claude Code writes the exact list it sends into its session log, so this is a measurement, not an estimate.

| | Dec 17 | Dec 20 |
|---|---|---|
| Skills in the list | 163 | 265 |
| Size of the list | 29,655 characters | 30,314 characters |
| Full description | 55 | 55 |
| Shortened description | 108 | 0 |
| Name only | 0 | 210 |

```
CAUSE:     The list was already full. 102 connector skills joined it (100 from Floot, 2 from Hugging Face), and
           descriptions were dropped to fit.
CONTROL:   Dec 17, same folder, same setup, without those 102: no skill was listed by name only.
COVERAGE:  All 108 of the owner's and plugins' skills that are now name-only had a shortened description on Dec 17.
           Claude Code was also updated between the two lists (2.1.347 to 2.1.353). The first name-only list was still
           on 2.1.347, so the update is not needed to explain it. A setting changed remotely can't be ruled out.
           Only this project's sessions were measured.
```

## What was built

`skillcheck/adapters/efficiency.py`, with its own score that no verdict reads. Hits on real skills, read-only:

| Rule | 62 installed skills | 45 plugin skills |
|---|---|---|
| Description over 600 characters | 5 | 3 |
| Description cut off at 1,536 characters | 0 | 0 |
| Started by hand, but still listed (a note, worth no points) | 0 | 0 |
| End of the instructions lost in a long chat (over 5,000 tokens) | 3 | 3 |
| "When to use" section in the body | 3 | 5 |
| Changelog, licence or credits in the body | 0 | 0 |
| Mostly code | 0 | 0 |
| Repeated text | 0 | 1 |
| File reached only through another file | 4 | 3 |
| Long file without a contents list | 7 | 13 |
| **Nothing to report** | **46** | **25** |

* Checked by hand on installed skills: the three "when to use" sections, seven of the long files, and the files
  reached indirectly in each of the four skills. No false alarm. The plugin hits were only spot-checked.
* "Started by hand" is a note, so Improve never acts on it: hiding a skill also stops Claude picking it from an
  ordinary request, and only the owner knows whether that is fine.
* The first version hung on a 120 KB file written to be slow. Skills are checked before anyone trusts them, so the
  patterns were replaced and a test now covers seven such files.

## Candidate rules tried on 62 installed skills

A trial run of draft rules, before building, to find the ones that cry wolf.

| Draft rule | Skills hit | Decision |
|---|---|---|
| Description over 600 characters | 5 | Build |
| Started only by hand, but still listed | 0 (30 are already hidden) | Build: free saving where it applies |
| Reference reached only through another file | 8 | Build, once per skill, skipping README, licences and nested skills |
| Long reference without a table of contents | 11 | Build, once per skill, only for files Claude is sent to |
| "When to use" section in the body | 4 | Build, but "When to use each" is about something else |
| Install, changelog or licence section | 1 | Build without install steps: the one hit was a step the skill needs |
| Text repeated in the body or in a reference | 1 | Build, skipping nested skills, the one hit being a false alarm |
| More than 8 code blocks, or over 60% code | 1 | Build the 60% part for large bodies; nine short commands are fine |
| Told to read a file every time | 1 | Not built: hard to tell from "read X first if…" |
| Very long line, long table, inserted command | 0 | Not built: nothing here to test against |
| Name repeated as the top heading | not tried | Not built: saves about five tokens |
