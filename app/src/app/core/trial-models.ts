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

export interface TaskAnswer {
  /** null when the answer could not be graded. */
  readonly passed: boolean | null;
  readonly answer: string;
  readonly missed: string;
}

export interface TaskResult {
  readonly id: string;
  readonly prompt: string;
  readonly should_use: boolean;
  readonly checks: readonly string[];
  readonly with: TaskAnswer;
  readonly without: TaskAnswer;
  readonly ungraded: boolean;
}

export interface TrialResult {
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
