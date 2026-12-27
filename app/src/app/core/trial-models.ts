/** What the Test tab reads from the engine: test tasks, runs by waza or Claude Code, and the sealed box they run in. */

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
  /** Written as matched variants; missing on sets written before the option. */
  readonly matched?: boolean;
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
  /** Only the first part is here; the whole answer is read with trials.answer. */
  readonly cut?: boolean;
  /** On a Claude Code run: true when this is Claude's own answer, not only what its judge was shown. */
  readonly whole?: boolean;
  /** The answer was too long to keep whole: even the one trials.answer reads lacks its end. */
  readonly clipped?: boolean;
}

export interface TaskResult {
  readonly id: string;
  readonly prompt: string;
  readonly should_use: boolean;
  readonly checks: readonly string[];
  readonly with: TaskAnswer;
  readonly without: TaskAnswer;
  /** Whether Claude used the skill in the half that had it. Only Claude Code's own test can tell; null when unknown. */
  readonly used_skill?: boolean | null;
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
  /** What the AI's calls cost in each half; missing on runs from before the cost was split. */
  readonly cost_with_usd?: number;
  readonly cost_without_usd?: number;
  /** One of five labels from AWS's skill eval: is the skill worth what it costs? Null when there's no cost to compare. */
  readonly worth?: Worth | null;
}

export interface Worth {
  readonly label:
    | 'better_on_both'
    | 'worth_the_cost'
    | 'cheaper_but_weaker'
    | 'worse_on_both'
    | 'rejected';
  /** Share of the checks gained (or lost, below 0) with the skill. */
  readonly quality_change: number;
  /** How much more (or less, below 0) the half with the skill cost, as a share of the half without. */
  readonly cost_change: number;
}

export interface TrialRun {
  readonly id: string;
  readonly version_id: string;
  readonly version_number: number;
  /** Who scored it: waza, or Claude Code's own plugin eval. */
  readonly tool: 'waza' | 'claude';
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
