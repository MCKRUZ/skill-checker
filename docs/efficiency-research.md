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

Claude Code writes the exact list it sends into its session logs, so this is a measurement, not an estimate. 1,014
lists of 100 or more skills were read from the 260 newest logs (September 17 to December 20), names and sizes only.

* **The list is full.** In chats with the larger models it stops at about 30,000 characters, however many skills there
  are. Chats with Haiku 4.5, whose memory is smaller, get about 10,000. The numbers below are from the larger size.
* **What doesn't fit loses its description.** Claude Code has two ways of doing this. Usually the skills it drops show
  only their name. From December 10 to 18 many chats cut each description short instead. Both happened with the same
  version on the same day, so the switch is Claude Code's own; why it changes is not known.
* **More skills, fewer descriptions.** Chats where the dropped skills show only their name:

| Skills in the list | Lists read | Skills that kept a description |
|---|---|---|
| 140 to 199 | 728 | 69 to 91 |
| 200 to 219 | 56 | 69 to 72 |
| 240 to 299 | 37 | 50 to 59 |

```
CAUSE:     The list is full, so each added skill pushes out descriptions. The newest additions are 102 connector
           skills (100 from Floot, 2 from Hugging Face), first seen on December 18.
CONTROL:   Lists without them, trimmed the same way: 69 to 91 skills kept a description. With them: 50 to 59.
COVERAGE:  Of the owner's and plugins' 163 skills here, 108 now show only a name. By the older lists, 70 to 90 would
           anyway. So the connectors explain about 20 to 35 of them; the rest were being dropped since September.
```

An earlier draft of this note blamed the connector skills for all of it, from two lists of one project. Reading the
other projects' logs disproved that.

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
* The Skills page gained a "Claude sees" column, read from a recent chat's log by `skillcheck/skill_listing.py`. Its
  size estimate no longer charges for skills only the user can start. Checked against a list of 254: every skill
  skillcheck expected Claude to see there was matched by name.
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

## Round 2 (2026-12-20): tools that measure a skill while it runs

Round 1 found text rules. This round looked for tools that measure what a skill does when Claude uses it. GitHub
searches, a web search, Reddit and YouTube found the tools below; they are what those searches turned up, not every
tool there is. "Read" means the tool's own docs or code were read; "README" means only its README was.

### Anthropic's own

* **`claude plugin eval`** (Claude Code v2.1.269+, installed here: v2.1.329). Read:
  <https://code.claude.com/docs/en/plugin-evals> and `claude plugin eval --help`.
  * Runs real Claude Code on test prompts, once with the plugin or skills folder and once without (`--ablation`), and
    reports `WITH`, `W/OUT`, the difference, and a list-price cost per case.
  * Graders: text patterns, "this tool was called" (`tool: Skill` can check that the skill fired), and an AI judge.
    No custom-code graders.
  * `--max-cost-usd` is a hard ceiling, checked before each run. `--json` gives the full result. One run at a time
    unless `-j` says otherwise.
  * **Not a sealed box.** Its help says it runs "on your machine, as you", that its sandboxing "is not a guarantee",
    and to "only evaluate plugins you trust". The HTML report is **published to claude.ai unless `--no-publish`**.
  * Only the plugin under test is loaded, so the user's other skills don't compete for the prompt.
* **skill-creator's trigger test** (`scripts/run_eval.py`, read in <https://github.com/anthropics/skills>).
  * Puts the skill in Claude's list and sends each test prompt through `claude -p`, stopping as soon as Claude picks
    a skill, so a try is short. Runs each prompt 3 times; a rate of 0.5 or more counts as triggered.
  * Runs in the user's real project, so the other installed skills do compete.
  * `run_loop.py` and `improve_description.py` rewrite the description to raise that rate. Its guide asks for
    "pushy" descriptions because Claude tends to under-trigger, which pulls against round 1's 600-character rule.
  * The format's owner recommends the same method, with separate training and checking prompts:
    <https://agentskills.io/skill-creation/optimizing-descriptions>.
* **`/skill-doctor`** (v2.1.252+). Read: <https://code.claude.com/docs/en/skills>. Shows each skill's context cost and how
  often it is used, and flags listed skills never used. It **does not work over Remote Control**; run it in a terminal
  on the PC. It overlaps skillcheck's "Claude sees" and usage columns.
* **New fact for round 1's listing section:** the same page says that when the list overflows, Claude Code drops
  descriptions "starting with the skills you invoke least". skillcheck makes no claim about the order, so nothing
  contradicts it.

### Others

| Tool | What it adds | Basis |
|---|---|---|
| google/skill-reach (Apache-2.0, 35★) | `reach overlap`: free ranking of installed skills that compete for the same request; a paid probe then checks what the model really picks. Its docs: high overlap "does not prove collision". | Read <https://google.github.io/skill-reach/> |
| aws-samples/sample-agent-skill-eval (MIT-0, 30★) | Sorts a with/without result into five labels by quality change and token change: better on both, trade-off, cheaper but weaker, worse on both, reject (quality down 5% or more). Its price table is from March 2025. | Read `skill_eval/functional.py` |
| momenbasel/skill-compact (MIT, 2★) | Refuses a shorter description that loses a trigger word: quoted phrases, `/commands`, kebab-case and CamelCase names, acronyms. | README |
| tripleyak/SkillForge (MIT, 922★) | A skill creator that runs a baseline before writing and keeps a skill only if a fresh agent does better with it. | README |
| modiqo/skillspec (Apache-2.0, 640★) | "Doctor" scores the risk that an agent won't follow a skill: late rules skipped, undeclared tools. | README |
| xigua-wang/skill-doctor (MIT, 267★) | Which copy of a skill wins across project, global and system folders; duplicate names; trigger overlap. | README |
| eliransu/skill-tax, fonecc/skill-trigger, claudekit/skillmark, YTruman/better-skill | Cost per skill from transcripts; an offline router that predicts collisions; a public benchmark board; a scoring standard (Chinese). | README |

### What people report

* YouTube, RUNLOG, <https://www.youtube.com/watch?v=T_HmYdF5Mhg>: five Claude Code skills against plain Claude with
  `claude plugin eval`, 70 runs, about $12. On four of five the skill didn't score better, one scored lower, and every
  skill cost more per run. He shows a run where both scored 1.0, so a single run can't tell them apart, and an AI
  grader passing a run it shouldn't have. One video's claim.
* YouTube, Hamel Husain, <https://www.youtube.com/watch?v=K85b9r-4RvI>: trying the eval tool on a writing skill, he
  builds the test cases from the ways the skill has actually failed in use.
* Reddit, <https://www.reddit.com/r/claudeskills/comments/1yariuf/>: evals use up tokens fast. Advice in the thread:
  plain checks instead of AI grading, a cheaper judge, work on the cheapest model first.
* Reddit, <https://www.reddit.com/r/ClaudeCode/comments/1ydhplp/>: six reasons a skill installs but never runs. These
  are about correctness, not cost. Read from skills-ref's code and skillcheck's own:
  * `allowed_tools` with an underscore: skills-ref reports "Unexpected fields". Caught.
  * A BOM, or a blank line, before `---`: skills-ref reads without stripping the BOM and requires `---` first. Caught.
  * A file named `skill.md`: skills-ref accepts it on purpose; Windows file names ignore case anyway.
  * A folder one level too deep: the Overview's "skill packs Claude Code doesn't load" card.
  * Two skills competing: `skillcheck/library.py`.
  * A description that says what but not when: not checked at the time; now checked (see below).

### Compared with skillcheck

| Question | skillcheck today | Best tool found |
|---|---|---|
| Does Claude pick the skill when it should, and not when it shouldn't? | Nothing | skill-creator's trigger test, or `claude plugin eval` with a `tool: Skill` grader |
| Does the skill make answers better, and at what cost? | waza, planned in the sealed box (it tests GitHub Copilot, with no dollar limit of its own) | `claude plugin eval --ablation`: real Claude Code, a cost ceiling, JSON results |
| Is the gain worth the cost? | AWS's five labels (built, see below) | AWS's five labels, on the same with/without numbers |
| Does shortening a description lose trigger words? | The trigger-word guard in Improve (built, see below) | skill-compact's trigger-word guard |
| Do two skills compete? | Word overlap (TF-IDF) and duplicate names | skill-reach's paid probe, to confirm a flagged pair |

**Already true in skillcheck, noted and not changed:** the overlap finding's message says "Overlapping skills compete
to trigger" as a fact. Google's docs say high overlap doesn't prove that. The finding is at most "medium", so alone it
can't move a verdict; softer wording would match the evidence.

**Recommendation, nothing built:** try `claude plugin eval` on one skill that passed, inside the sealed box, with
`--no-publish`, `--max-cost-usd` and `-j 1`, reusing waza's tasks for executive-eye. If it works there, it answers
both "does it trigger" and "is it worth it" with Claude Code itself.
The free pieces, the trigger-word guard and the five labels, need no new tool.

### Built from round 2 (2026-12-20)

* **"Says when to use it"** (`no-when-in-description`, low, 6 points) in `skillcheck/adapters/efficiency.py`, next to
  the other listing rules. It is skipped when the skill has a `when_to_use` field or says it is started by hand. On
  the 78 installed skills Claude sees, it flags the same 9 the trial did.
* **Trigger-word guard** in `skillcheck/trigger_words.py`, used by Improve. It follows skill-compact's kinds of words
  (quoted phrases, /commands, kebab-case and CamelCase names, acronyms), leaving out everyday hyphenated words such as
  "self-contained" and shouted words such as "NOT". The maker's brief names the words to keep. When a maker makes the
  listed text shorter and drops one that Claude could see (within the first 1,536 characters), the new version is
  thrown away and the error names the lost words. Moving a word into `when_to_use` doesn't count as losing it.
* **Five worth-it labels** on waza's with/without result (`waza.worth`), following AWS's sample-agent-skill-eval
  (MIT-0): rejected when 5% or more of the checks are lost, otherwise better on both, worth the cost, cheaper but
  weaker, or worse on both. Two differences from AWS: the cost is in dollars, not tokens, and a gap skillcheck's chance
  test calls unclear counts as no change. The relay now keeps the cost of each half; the judge's calls count in
  neither. Runs from before this change have no label.
* **`claude plugin eval` as a second scorer** (`skillcheck/plugin_eval.py`), on the Test tab as "Test with Claude
  Code". The skill is wrapped as a one-skill plugin, `skillcheck-<name>`, with one eval case per test task and one
  judged check (`type: llm`) per line of the task's checklist, plus a `tool: Skill` grader that says whether Claude
  used the skill. The run uses `--ablation with-without`, `--no-publish`, `-j 1`, `--runs 1`, `--threshold 0`,
  `--disallow-tools Agent`, Sonnet 5.5 for the tasks and Haiku 5.5 as the judge. `--max-cost-usd` is set to 80% of
  the box limit, and the relay holds the hard limit. A free rehearsal in practice mode runs first; the paid run starts
  only when every scripted mark came through.
  * The results file's shape was read from a free local run through the practice relay (2.1.329), because the docs
    don't name every field. The relay tells the halves apart by the `plugin:skill` line that appears in the system
    prompt only when the plugin is loaded, and the judge by its model.
  * The score follows waza's rules: checks counted per task, the same chance test, the same 85%-graded floor, and the
    same five labels. A broken run (`error` set) leaves its checks unmarked.
  * Two-arm runs leave `tool: Skill` graders out of the score (`scored: false`), so whether Claude used the skill is
    shown as a note, never mixed into the score.
  * `claude plugin eval` needs git 2.31 or newer. The box gets Debian's git 2.39.5, pinned to one day's snapshot.
  * It prints nothing until it finishes, so the box's stall timer also counts each call the relay sees as a sign
    of life. Before that fix, the first paid run was killed as "silent" after 15 minutes, at $1.09, with no score.
  * **First real run (2026-12-21), executive-eye v1, 10 tasks x 5 checks, one run each, Sonnet 5.5 worker,
    Haiku 5.5 judge:** 43 of 50 checks met with the skill and 43 of 50 without, so the chance test reads it as
    unclear. Cost $1.20 over 325 calls in 17 minutes ($0.61 with, $0.48 without), labelled "costs more, with no
    clear gain".
    - Claude used the skill on only 5 of the 9 tasks that need it, and stayed out of the 1 task that doesn't.
    - On the 5 tasks where it used the skill, it met 23 of 25 checks, against 20 of 25 without. Five tasks is too
      few for the chance test, so this is a lead, not a finding.
    - On the 4 tasks where it didn't use the skill, both halves were plain Claude. They differed by up to 3 checks
      on one task (t09), which shows how much a single run per task varies.
    - So the headline score mixes two things: whether Claude reaches for the skill, and whether the skill helps
      once it does. For executive-eye the first looks like the bottleneck, which is the skill's description.
  * **Second run (2026-12-21), a rewritten description, same 10 tasks, same setup.** The new description (573
    characters, all 9 old trigger phrases kept) names summaries for a named reader, skim-friendly versions, email
    threads and must-not-miss lists, and rules out proofreading only. Only the description changed.
    - Claude used the skill on all 9 tasks that need it (up from 5), and still stayed out of the proofreading task.
    - Checks met: 44 of 50 with the skill, 45 of 50 without. Unclear again. Cost $1.25 over 330 calls in 18 minutes
      ($0.66 with, $0.48 without).
    - So the description now does its job, but the skill's answers score no better than plain Claude's. Plain
      Claude already meets 90% of these checks, which leaves little room to show a gain: the tasks are too easy
      to tell the two apart.
    - Caveat: the description was written after reading these tasks, so 9 of 9 on the same tasks likely flatters
      it. Unseen tasks would test it fairly.
    - Noise: between the two runs, plain Claude's half of the same task moved by 1 check on 4 of 10 tasks (t03-t06).
  * **Third run (2026-12-21), the rewritten description on 10 new, harder tasks it had never seen.** Each task hid a
    trap: a "green" status the numbers contradict, a decision reversed later in an email thread, two different
    totals, staff names that must not reach a customer notice, a launch date changed mid-meeting, a buried API
    shutdown, a test result that isn't significant, a buried policy change, an expired vendor security report, and a
    missed grant target.
    - Claude used the skill on all 10. This is the fair test of the description, and it passed.
    - Checks met: 47 of 50 with the skill, 46 of 50 without. Unclear. Cost $0.70 over 330 calls in 11 minutes
      ($0.41 with, $0.24 without, so 67% more with the skill).
    - Plain Claude caught nearly every trap. Read by hand, its h01 and h03 answers really do lead with the slip, the
      $260k decision, the $447k total and both board votes, so the judge was not being lenient.
    - Across all 20 tasks the rewrite was tested on: 91 of 100 checks with the skill, 91 of 100 without.
    - The chance test needs at least 6 tasks to ever read "better" or "worse": with 5, even a clean sweep comes out
      at 0.0625 against the 0.05 bar. With 10, the skill must win about 9 of them.
    - Not covered: the box gives Claude only Read, Glob, Grep and Skill, so the skill's last step (a fresh helper
      re-reads the result as the reader would) cannot run there. The worker is Sonnet 5.5.
  * **Decision (2026-12-21):** Matt kept executive-eye version 1. The rewritten description stays a scratch copy and
    is not installed, because it would make Claude use a skill that costs more with no measured gain.

## Skills that name tools you no longer have (2026-12-21)

A skill that tells Claude to call a tool that is gone costs a session twice: Claude looks for the tool, then works
around it. deep-research-plus v1 and v2 still told Claude to use Bifrost and `sequential_thinking` weeks after both
were removed. This free check finds that.

* **Where the tool lists come from.** Each session log records the tools that session was given, in
  `deferred_tools_delta` attachments: tool names in `addedNames`, `readdedNames` and `surfacedNames`, server names in
  `pendingMcpServers`, `needsAuthMcpServers` and `failedMcpServers`. skillcheck keeps the last time each name was seen.
  The logs here go back to 2026-09-17. `deferred_tools_record` holds no names.
* **How a name is judged.** A tool seen in the last 14 days is present; one seen only before then is gone. A bare
  backticked name counts only when it matches a name the logs once held and is at least 6 characters long. A renamed
  claude.ai connector is reported as renamed, not gone. A server set up for some projects only is flagged in skills
  that load everywhere. Synced claude.ai skills are skipped.
* **What the logs can't show.** Bifrost never appears in any session log: it was a gateway in front of the servers,
  not a server Claude saw. So Settings has a list of retired tool names, matched as whole words in SKILL.md only.
* **Correction to the plan.** skillcheck only turns tool servers on and off; it never removes one. So "add a server to
  the retired list when you remove it through skillcheck" can't happen. A server turned off drops out of the recent
  logs within 14 days and is caught without the list.
* **Where it shows.** A low, structure finding in every check (it never changes a verdict), and an item on Your setup
  that runs the same check over every installed skill.
* **Prototype on real data.** 345 skills; 12 name full tool names; 11 hits, all for situational servers (remote
  devices, memory, skins, ElevenLabs). Old logs list `mcp__sequential-thinking__sequentialthinking`, still set up as a
  project server in one project.
* **First run.** The new log reader re-reads every session log once (about 14 GB) after the app restarts. Until
  that whole read finishes, the check says the logs aren't fully read yet instead of judging from part of them,
  which could call a tool used this week gone.
* **Only tool-server tools can be gone.** The logs list just the tools that load on demand. On the first real read
  (2026-12-21, 6,079 logs), 9 skills were flagged for `AskUserQuestion` and 1 for `Workflow`, both Claude Code's
  own tools and both still here: they became always loaded and stopped being listed. `Read` and `Bash` were never
  listed at all. Claude Code's own tools are now never judged gone. After the fix: 1 of 62 personal skills
  flagged (mcp-servers, for a server set up in one project only).
* **Renames.** A tool is called renamed only when every tool its old server had now sits on one other server.
  One shared tool name, like `search`, proves nothing.
