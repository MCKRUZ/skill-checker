/** What the Test tab reads from the engine: test tasks, waza runs, and the sealed box they run in. */

/** Who sees a task: SkillOpt learns on some, picks a winner on others, and never receives the exam or the task the
 * skill should stay out of (''). */
export type TaskGroup = 'learn' | 'gate' | 'exam' | '';

export interface TestTask {
  readonly id: string;
  readonly prompt: string;
  readonly expected: string;
  readonly checks: readonly string[];
  /** False for a task the skill should stay out of. */
  readonly should_use: boolean;
  readonly group: TaskGroup;
}

export interface TestTasks {
  readonly tasks: readonly TestTask[];
  /** Why the box can't test this skill fairly, or ''. */
  readonly unfair: string;
  readonly cost_usd: number;
  readonly written_at: string;
}

/** The judge's mark for one check: null when it gave none, or marked it both ways. */
export interface CheckMark {
  readonly met: boolean | null;
  readonly why: string;
}

export interface TaskAnswer {
  readonly answer: string;
  /** One for each check, in order. */
  readonly marks?: readonly CheckMark[];
  /** Why none of it could be graded, or ''. */
  readonly error?: string;
  /** Instead of marks, on a run scored by whole tasks. */
  readonly passed?: boolean | null;
  readonly missed?: string;
}

export interface TaskResult {
  readonly id: string;
  readonly prompt: string;
  readonly should_use: boolean;
  readonly checks: readonly string[];
  readonly with: TaskAnswer;
  readonly without: TaskAnswer;
}

export interface TrialResult {
  /** Missing on a run scored by whole tasks, the older way. */
  readonly per?: 'check';
  readonly with: number;
  readonly without: number;
  readonly of: number;
  readonly reading: 'better' | 'worse' | 'unclear';
  readonly tasks: readonly TaskResult[];
  readonly cost_usd: number;
  readonly calls: number;
  readonly duration_s: number;
  readonly unfair: string;
}

export interface TrialRun {
  readonly id: string;
  readonly version_id: string;
  readonly version_number: number;
  readonly status: 'running' | 'done' | 'error' | 'cancelled';
  readonly result: TrialResult | null;
  readonly error: string;
  readonly cost_usd: number | null;
  readonly started_at: string;
  readonly finished_at: string | null;
}

export interface Trials {
  readonly tasks: TestTasks | null;
  readonly runs: readonly TrialRun[];
}

export interface BoxStatus {
  readonly ready: boolean;
  readonly why: string;
  /** The only thing missing is the box itself, so a button can build it. */
  readonly can_build: boolean;
}
