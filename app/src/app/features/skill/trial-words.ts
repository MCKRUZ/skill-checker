import { Version } from '../../core/models';
import { BoxStatus, TaskGroup, TestTasks, TrialResult, TrialRun } from '../../core/trial-models';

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
  return {
    ...READINGS[r.reading],
    score: `${r.with} of ${r.of} with the skill, ${r.without} of ${r.of} without`,
  };
}

/** What to keep in mind about one score: each is a reason it may mislead. */
export function notes(
  run: TrialRun,
  versions: readonly Version[],
  tasks: TestTasks | null,
): string[] {
  const unfair = run.result?.unfair;
  const older = !!tasks && Date.parse(run.started_at) < Date.parse(tasks.written_at);
  return [
    unfair ? `The box can't test this skill fairly. ${unfair}` : '',
    older ? "This run used older test tasks, so don't compare it with newer runs." : '',
    practised(run.version_id, versions)
      ? 'SkillOpt practised on some of these tasks before this version, so the score flatters it.'
      : '',
  ].filter(Boolean);
}

/** Whether SkillOpt wrote this version or one it was made from. */
function practised(versionId: string, versions: readonly Version[]): boolean {
  const v = versions.find((x) => x.id === versionId);
  if (!v) return false;
  if (v.created_by === 'skillopt') return true;
  return !!v.parent_id && practised(v.parent_id, versions);
}

export const GROUP_WORDS: Record<TaskGroup, string> = {
  learn: 'SkillOpt practises on it',
  gate: 'SkillOpt picks the best rule with it',
  exam: 'Final exam, hidden from SkillOpt',
  none: 'waza only',
};
