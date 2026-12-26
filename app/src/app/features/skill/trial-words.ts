import { Version } from '../../core/models';
import {
  BoxStatus,
  TaskAnswer,
  TaskGroup,
  TaskResult,
  TestTasks,
  TrialResult,
  TrialRun,
  Worth,
} from '../../core/trial-models';
import { dollars } from '../usage/usage-words';

const BUSY = 'Another job is working on this skill';
const NOT_PASSED = 'Only a version that passed its check can be tested';

/** Whether the newest full check passed this version; a check of one tool alone decides nothing. */
export function passedCheck(version: Version | undefined): boolean {
  const full = version?.checks?.find((c) => c.status === 'done' && !c.options?.only?.length);
  return full?.verdict === 'PASS';
}

/** Why test tasks can't be written from this version now, or ''. */
export function cannotWrite(version: Version | undefined, busy: boolean): string {
  if (busy) return BUSY;
  return passedCheck(version) ? '' : NOT_PASSED;
}

/** Why waza or SkillOpt can't start on this version now, or ''. */
export function cannotTest(
  version: Version | undefined,
  tasks: TestTasks | null,
  box: BoxStatus | null,
  busy: boolean,
): string {
  const first = cannotWrite(version, busy);
  if (first) return first;
  if (!tasks) return 'Write the test tasks first';
  if (!box) return 'Looking at the sealed box…';
  return box.ready ? '' : box.why;
}

export interface Headline {
  readonly title: string;
  readonly score: string;
  readonly tone: 'good' | 'bad' | 'plain';
}

const READINGS: Record<TrialResult['reading'], Pick<Headline, 'title' | 'tone'>> = {
  better: { title: 'The skill helped', tone: 'good' },
  worse: { title: 'The skill made things worse', tone: 'bad' },
  unclear: { title: 'No clear difference', tone: 'plain' },
};

export function headline(r: TrialResult): Headline {
  if (r.unfair) return { title: "Can't be tested fairly", score: r.unfair, tone: 'plain' };
  const unit = r.per ? 'checks met' : 'tasks passed';
  return {
    ...(r.per ? READINGS[r.reading] : { title: 'Scored the older way', tone: 'plain' }),
    score: `${r.with} of ${r.of} ${unit} with the skill, ${r.without} of ${r.of} without`,
  };
}

const WORTH: Record<Worth['label'], Pick<Headline, 'title' | 'tone'>> = {
  better_on_both: { title: 'Worth it: as good or better, for less', tone: 'good' },
  worth_the_cost: { title: 'Better, but it costs more', tone: 'plain' },
  cheaper_but_weaker: { title: 'Cheaper, but a little weaker', tone: 'plain' },
  worse_on_both: { title: 'Costs more, with no clear gain', tone: 'bad' },
  rejected: { title: 'Not worth it: it makes the work worse', tone: 'bad' },
};

export interface WorthLine {
  readonly title: string;
  readonly detail: string;
  readonly tone: Headline['tone'];
}

/** Whether the skill is worth what it costs, or null for a run from before each half's cost was kept. */
export function worthLine(r: TrialResult): WorthLine | null {
  const w = r.worth;
  if (!w || r.unfair || r.cost_with_usd === undefined || r.cost_without_usd === undefined)
    return null;
  const change = `${Math.round(Math.abs(w.cost_change) * 100)}% ${w.cost_change < 0 ? 'less' : 'more'}`;
  return {
    ...WORTH[w.label],
    detail:
      `The AI's work cost ${dollars(r.cost_with_usd)} with the skill and ${dollars(r.cost_without_usd)} ` +
      `without it, ${change}. The judge's calls count in neither.`,
  };
}

const TOOLS: Record<TrialRun['tool'], string> = { waza: 'waza', claude: 'Claude Code' };

/** The tool that scored a run, as the page names it. */
export function toolName(run: TrialRun): string {
  return TOOLS[run.tool];
}

/** How well Claude chose when to use the skill, or null when the run can't tell (waza's can't). */
export function pickedLine(r: TrialResult): string | null {
  const known = r.tasks.filter((t) => typeof t.used_skill === 'boolean');
  if (!known.length) return null;
  const need = known.filter((t) => t.should_use);
  const stay = known.filter((t) => !t.should_use);
  const used = need.filter((t) => t.used_skill).length;
  const out = stay.filter((t) => !t.used_skill).length;
  const parts = [
    need.length ? `used the skill on ${used} of ${need.length} tasks that need it` : '',
    stay.length ? `stayed out of ${out} of ${stay.length} it should leave alone` : '',
  ].filter(Boolean);
  return `Claude ${parts.join(', and ')}.`;
}

/**
 * When Claude chose wrong about using the skill, what to fix: the description, which is what Claude reads to decide,
 * not the instructions. Null when it chose right every time, or the run can't tell.
 */
export function descriptionAdvice(r: TrialResult): string | null {
  const known = r.tasks.filter((t) => typeof t.used_skill === 'boolean');
  const skipped = known.filter((t) => t.should_use && !t.used_skill).length;
  const intruded = known.filter((t) => !t.should_use && t.used_skill).length;
  const parts = [
    skipped
      ? `Claude didn't pick the skill on ${skipped} ${skipped === 1 ? 'task that needs it' : 'tasks that need it'}. ` +
        'Claude decides from the description, so fix the description first: better instructions can’t help a ' +
        'skill that isn’t picked, and SkillOpt only changes the instructions.'
      : '',
    intruded
      ? `Claude used the skill on ${intruded} ${intruded === 1 ? 'task' : 'tasks'} it should leave alone, so the ` +
        'description may be too broad.'
      : '',
  ].filter(Boolean);
  return parts.length ? parts.join(' ') : null;
}

export interface Miss {
  readonly task: number;
  readonly check: string;
  readonly why: string;
}

/** Every check one half missed, so a small gap can't hide a serious miss. */
export function misses(r: TrialResult, half: 'with' | 'without'): Miss[] {
  return r.tasks.flatMap((t, i) =>
    (t[half].marks ?? []).flatMap((m, n) =>
      m.met === false ? [{ task: i + 1, check: t.checks[n], why: m.why }] : [],
    ),
  );
}

/**
 * Checks that neither answer met. They can't show a difference between the halves, and each means one of two
 * things: the check asks for something its request doesn't, or the task is harder than any answer manages. A check
 * some other finished run met, on the same request, is left out: then the task is not beyond every answer.
 */
export function bothMissed(r: TrialResult, runs: readonly TrialResult[] = [r]): Miss[] {
  if (!r.per || r.unfair) return [];
  const missedBoth = (t: TaskResult, n: number) =>
    t.with.marks?.[n]?.met === false && t.without.marks?.[n]?.met === false;
  const metElsewhere = (t: TaskResult, check: string) =>
    runs.some(
      (other) =>
        other.per &&
        !other.unfair &&
        other.tasks.some((o) => {
          const n = o.id === t.id && o.prompt === t.prompt ? o.checks.indexOf(check) : -1;
          return n >= 0 && (o.with.marks?.[n]?.met === true || o.without.marks?.[n]?.met === true);
        }),
    );
  return r.tasks.flatMap((t, i) =>
    t.checks.flatMap((check, n) =>
      missedBoth(t, n) && !metElsewhere(t, check)
        ? [{ task: i + 1, check, why: t.with.marks?.[n]?.why ?? '' }]
        : [],
    ),
  );
}

/** One answer's own score. */
export function tally(answer: TaskAnswer): string {
  if (answer.passed !== undefined && answer.passed !== null)
    return answer.passed ? 'passed' : 'failed';
  const graded = (answer.marks ?? []).filter((m) => m.met !== null);
  if (!graded.length) return 'not graded';
  return `${graded.filter((m) => m.met).length} of ${graded.length} checks met`;
}

/** How many checks the score leaves out, because the judge didn't mark them in both halves. */
export function leftOut(r: TrialResult): number {
  if (!r.per || r.unfair) return 0;
  return r.tasks.reduce((sum, t) => sum + t.checks.length, 0) - r.of;
}

/** What to keep in mind about one score: each is a reason it may mislead. */
export function notes(
  run: TrialRun,
  versions: readonly Version[],
  tasks: TestTasks | null,
): string[] {
  const older = !!tasks && Date.parse(run.started_at) < Date.parse(tasks.written_at);
  return [
    run.result && !run.result.per
      ? "One missed check failed a whole task then, so don't compare this with newer scores."
      : '',
    older ? "This run used older test tasks, so don't compare it with newer runs." : '',
    practised(run.version_id, versions)
      ? 'This version, or one it was made from, practised on some of these tasks, so the score flatters it.'
      : '',
  ].filter(Boolean);
}

/** Whether this version, or one it was made from, was written by SkillOpt or from test results. */
function practised(versionId: string, versions: readonly Version[]): boolean {
  const v = versions.find((x) => x.id === versionId);
  if (!v) return false;
  if (v.created_by === 'skillopt' || v.practised) return true;
  return !!v.parent_id && practised(v.parent_id, versions);
}

export const GROUP_WORDS: Record<TaskGroup, string> = {
  learn: 'SkillOpt practises on it',
  gate: 'SkillOpt picks the best rule with it',
  exam: 'Final exam, hidden from SkillOpt',
  '': 'waza only',
};
