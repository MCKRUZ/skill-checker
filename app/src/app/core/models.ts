/** Shapes of what the engine sends. They mirror skillcheck/service (Python) and skillcheck/models.py. */

export type Verdict = 'PASS' | 'REVIEW' | 'BLOCK' | 'INCOMPLETE';
export type Severity = 'critical' | 'high' | 'medium' | 'low' | 'info';
export type Stage =
  | 'imported'
  | 'checking'
  | 'needs_review'
  | 'improving'
  | 'approved'
  | 'blocked'
  | 'installed';

export const SEVERITIES: readonly Severity[] = ['critical', 'high', 'medium', 'low', 'info'];

export interface Scores {
  readonly security: number | null;
  readonly quality: number | null;
  readonly reputation: number | null;
  readonly live: number | null;
  readonly security_tools_ran?: number;
  readonly security_tools_flagging?: number;
  readonly flagging_tools?: readonly string[];
  readonly clusters?: readonly Cluster[];
  readonly category_matrix?: Readonly<Record<string, Readonly<Record<string, Severity>>>>;
  readonly total_findings?: number;
}

export interface Cluster {
  readonly category: string;
  readonly display_file: string;
  readonly line: number | null;
  readonly severity: Severity;
  readonly tools: readonly string[];
  readonly titles: readonly string[];
  readonly confirmations: number;
}

export interface Check {
  readonly id: string;
  readonly version_id: string;
  readonly status: 'running' | 'done' | 'error' | 'cancelled' | 'interrupted';
  readonly verdict: Verdict | '';
  readonly scores: Scores;
  readonly reasons: readonly string[];
  readonly report_dir: string;
  readonly options?: { readonly only?: readonly string[] } | null;
  readonly started_at: string;
  readonly finished_at: string | null;
}

export interface Version {
  readonly id: string;
  readonly skill_id: string;
  readonly number: number;
  readonly path: string;
  readonly parent_id: string | null;
  readonly created_by: string;
  readonly note: string;
  readonly digest: string;
  readonly created_at: string;
  readonly checks?: readonly Check[];
}

export interface SkillSummary {
  readonly id: string;
  readonly name: string;
  readonly description: string;
  readonly origin_type: string;
  readonly origin_ref: string;
  readonly origin: Readonly<Record<string, unknown>>;
  readonly stage: Stage;
  readonly created_at: string;
  readonly updated_at: string;
  readonly latest_version: Version | null;
  readonly latest_check: Check | null;
  readonly latest_pipeline: Pipeline | null;
  /** Runs found in Claude Code's session logs; null when none were found. */
  readonly usage?: SkillUsage | null;
  /** A global copy set aside that is back in the skills folder (its installer, or a person, put it back). */
  readonly returned?: boolean;
  /** Where Claude Code's own switch has it off; null for skills it can't switch (plugin, Claude.ai, imports). */
  readonly switch?: SwitchInfo | null;
}

/**
 * Claude Code's skillOverrides switch for one skill. It goes by name, so it covers every copy with that name.
 * A global skill is 'some' when it is off in some projects only.
 */
export interface SwitchInfo {
  readonly state: 'on' | 'off' | 'some';
  /** Projects where it is off (for a global skill on everywhere else, or a project skill's own project). */
  readonly off_in: readonly string[];
  /** Projects where a global skill that is off everywhere is still switched on. */
  readonly on_in: readonly string[];
}

/** One change to a switch: skillcheck's own (undoable), or one seen in the settings files ('seen'). */
export interface SwitchChange {
  readonly id: string;
  readonly section: 'skillOverrides' | 'enabledPlugins';
  readonly name: string;
  readonly file: string;
  readonly project: string;
  readonly before: unknown;
  readonly after: unknown;
  readonly source: 'skillcheck' | 'seen';
  readonly texts: readonly string[] | null;
  readonly at: string;
  readonly undone_at: string | null;
}

/** Another skill with the same name, and what Claude Code does with it. */
export interface SameNameCopy {
  readonly id: string;
  readonly name: string;
  readonly origin: Readonly<Record<string, unknown>>;
  /**
   * plugin: runs under its plugin's name, beside the others. claude_ai: synced from the account. global: a global
   * copy. aside: a global copy set aside. project: a project's copy that runs there. project_shadowed: a project's
   * copy that doesn't run, because the global copy runs first. off: switched off by name.
   */
  readonly role: 'plugin' | 'claude_ai' | 'global' | 'aside' | 'project' | 'project_shadowed' | 'off';
  readonly switch: SwitchInfo | null;
}

/** A plugin Claude Code has installed, for the Plugins page. */
export interface PluginInfo {
  readonly id: string;
  readonly name: string;
  readonly marketplace: string;
  readonly synced: boolean;
  /** The project it is installed for, or '' when it is installed for every project. */
  readonly project: string;
  readonly on: boolean;
  /** Projects where it is switched the other way. */
  readonly differs_in: readonly string[];
  /** Its skills on the board. */
  readonly skills: readonly { readonly id: string; readonly name: string }[];
  readonly skill_names: readonly string[];
  /** Why the switch may not hold everywhere; '' when there is nothing to warn about. */
  readonly warning: string;
  readonly changes: readonly SwitchChange[];
}

/** For each folder change ('move', 'aside'), why it can't be made for this skill now; '' when it can. */
export type ReorgCheck = Readonly<Record<'move' | 'aside', string>>;

/** A move into a project, or setting a global copy aside; kept so it can be undone. */
export interface ReorgChange {
  readonly id: string;
  readonly skill_id: string;
  readonly action: 'move' | 'aside';
  /** copy | link for a move; empty otherwise. */
  readonly mode: string;
  readonly project: string;
  /** What was done, step by step, in plain words. */
  readonly texts: readonly string[];
  readonly at: string;
  readonly undone_at: string | null;
}

/** What a change would do (a switch, a move, a set-aside), made from the files as they are now. */
export interface ReorgPreview {
  readonly allowed: boolean;
  readonly reason: string;
  readonly steps: readonly string[];
  readonly notes: readonly string[];
}

/** A project Claude Code has opened, where a skill can be moved. */
export interface ProjectChoice {
  readonly path: string;
  readonly name: string;
}

/** How a skill has been used, from Claude Code's session logs. */
export interface SkillUsage {
  readonly uses: number;
  readonly uses_30d: number;
  readonly uses_90d: number;
  /** Claude chose the skill itself. */
  readonly by_claude: number;
  /** Someone typed it as a slash command. */
  readonly by_command: number;
  readonly last_used: string;
  readonly projects: readonly { readonly project: string; readonly uses: number }[];
}

/** How complete the usage history is. */
export interface UsageSummary {
  readonly runs: number;
  readonly matched: number;
  readonly first_run: string;
  readonly last_scan: string;
  readonly files: number;
  /** Runs whose name fits several skills, so none is credited. */
  readonly ambiguous: readonly { readonly name: string; readonly uses: number }[];
  /** Built-in commands, and skills Claude Code no longer loads. */
  readonly unmatched: readonly { readonly name: string; readonly uses: number }[];
  /** Skills Claude Code loads that are not on the board (e.g. skipped as too large). */
  readonly not_imported: readonly { readonly name: string; readonly uses: number }[];
}

export interface Install {
  readonly id: string;
  readonly skill_id: string;
  readonly version_id: string;
  readonly target_path: string;
  readonly backup_path: string;
  readonly verdict: Verdict;
  readonly digest: string;
  readonly installed_at: string;
  readonly removed_at: string | null;
}

export interface SkillDetail extends SkillSummary {
  readonly versions: readonly Version[];
  readonly installs: readonly Install[];
  readonly makes: readonly Make[];
  readonly pipelines: readonly Pipeline[];
  readonly changes: readonly ReorgChange[];
  readonly switch_changes: readonly SwitchChange[];
  readonly same_name: readonly SameNameCopy[];
}

/** One maker run (improve a version, or write a new skill). */
export interface Make {
  readonly id: string;
  readonly skill_id: string | null;
  readonly maker: string;
  readonly mode: 'improve' | 'create';
  readonly from_version_id: string | null;
  readonly to_version_id: string | null;
  readonly status: 'running' | 'done' | 'no_change' | 'error' | 'cancelled';
  readonly summary: string;
  readonly error: string;
  readonly cost_usd: number | null;
  readonly started_at: string;
  readonly finished_at: string | null;
}

export type PipelineOutcome =
  | 'running'
  | 'approved'
  | 'blocked'
  | 'incomplete'
  | 'needs_review'
  | 'no_progress'
  | 'maker_failed'
  | 'cancelled'
  | 'error';

export interface PipelineStep {
  readonly kind: 'check' | 'improve' | 'install' | 'error';
  readonly version_id?: string;
  readonly check_id?: string;
  readonly verdict?: Verdict;
  readonly score?: number | null;
  readonly make_id?: string;
  readonly status?: Make['status'];
  readonly to_version_id?: string | null;
  readonly cost_usd?: number | null;
  readonly install_id?: string;
  readonly target_path?: string;
  readonly error?: string;
}

/** One run of the continuous workflow on a skill. */
export interface Pipeline {
  readonly id: string;
  readonly skill_id: string;
  readonly status: PipelineOutcome;
  readonly steps: readonly PipelineStep[];
  readonly started_at: string;
  readonly finished_at: string | null;
}

export interface MakerInfo {
  readonly id: string;
  readonly display: string;
  readonly description: string;
  readonly source: string;
  readonly ready: boolean;
  readonly why_not: string;
}

export interface InstallPreview {
  readonly version_id: string;
  readonly name: string;
  readonly target_path: string;
  readonly verdict: Verdict | '';
  readonly allowed: 'yes' | 'override' | 'no';
  readonly reason: string;
  readonly exists: boolean;
  readonly replaces_install: Install | null;
  readonly replaces_other: boolean;
  readonly changes: {
    readonly added: readonly string[];
    readonly removed: readonly string[];
    readonly changed: readonly string[];
  } | null;
}

export interface ManagedInstall extends Install {
  readonly skill_name: string;
  readonly version_number: number | null;
  readonly present: boolean;
  readonly modified: boolean;
}

export interface InstallsList {
  readonly root: string;
  readonly managed: readonly ManagedInstall[];
  readonly others: readonly string[];
}

export interface Finding {
  readonly tool: string;
  readonly severity: Severity;
  readonly title: string;
  readonly category: string;
  readonly rule: string;
  readonly message: string;
  readonly file: string;
  readonly line: number | null;
  readonly evidence: string;
  readonly remediation: string;
}

export interface ToolRun {
  readonly tool: string;
  readonly display: string;
  readonly kind: string;
  readonly status: 'ok' | 'skipped' | 'error';
  readonly reason: string;
  readonly duration_s: number;
  readonly findings: readonly Finding[];
  readonly score: number | null;
  readonly verdict: string;
  readonly metrics: Readonly<Record<string, unknown>>;
  readonly links: Readonly<Record<string, string>>;
  readonly counts: Readonly<Record<Severity, number>>;
  readonly flagged: boolean;
}

export interface SkillResult {
  readonly skill: {
    readonly name: string;
    readonly rel: string;
    readonly files: readonly string[];
  };
  readonly runs: readonly ToolRun[];
  readonly scores: Scores;
  readonly verdict: Verdict;
  readonly verdict_reasons: readonly string[];
}

export interface Report {
  readonly mode: string;
  readonly target: string;
  readonly generated_at: string;
  readonly results: readonly SkillResult[];
  readonly environment: Readonly<Record<string, unknown>>;
}

export interface ToolInfo {
  readonly id: string;
  readonly display: string;
  readonly kind: string;
  readonly homepage: string;
  readonly install: string;
  readonly opt_in: string;
  readonly scope: string;
  readonly installed: boolean;
  readonly path: string;
  readonly description: string;
  readonly ready: boolean;
  readonly why_not: string;
  readonly state: 'ready' | 'missing' | 'off' | 'needs setup';
  readonly skipped_by_user: boolean;
  readonly source: 'adapter' | 'recipe';
}

export interface JobView {
  readonly id: string;
  readonly kind: string;
  readonly title: string;
  readonly subject: string;
  readonly status: 'running' | 'done' | 'error' | 'cancelled';
  readonly started_at: string;
  readonly finished_at: string;
  readonly error: string;
  /** Skills this job holds; no other job can start on them until it ends. */
  readonly claims?: readonly string[];
  readonly progress: {
    readonly text?: string;
    readonly check?: {
      readonly total: number;
      readonly done: number;
      readonly tools: ReadonlyArray<{
        readonly tool: string;
        readonly display: string;
        readonly status: 'running' | 'ok' | 'skipped' | 'error';
        readonly findings: number;
        readonly reason: string;
        readonly duration: number;
      }>;
    };
  };
}

export interface Settings {
  readonly llm: boolean;
  readonly live: boolean;
  readonly upload: boolean;
  readonly workers: number;
  readonly timeout: number;
  readonly skip: readonly string[];
  readonly install_root: string;
  readonly auto_improve: boolean;
  readonly auto_install: boolean;
  readonly max_improve_attempts: number;
  readonly maker: string;
  readonly maker_model: string;
  readonly maker_timeout: number;
  readonly maker_budget_usd: number;
}

export interface EngineEvent {
  readonly event: string;
  readonly data: Readonly<Record<string, unknown>> & {
    readonly job?: string;
    readonly subject?: string;
  };
}

export interface FileChange {
  readonly path: string;
  readonly status: 'added' | 'removed' | 'changed';
  readonly binary: boolean;
  readonly added: number;
  readonly removed: number;
  /** Unified diff text; empty for binary or very large files. */
  readonly diff: string;
  readonly truncated?: boolean;
  /** The file switched between Windows and Unix line endings (not shown as line changes). */
  readonly line_endings_changed?: boolean;
}

/** What changed from one version of a skill to another (by default, from its parent). */
export interface VersionDiff {
  readonly base_id: string;
  readonly base_number: number;
  readonly version_id: string;
  readonly version_number: number;
  readonly files: readonly FileChange[];
  readonly summary: { readonly added: number; readonly removed: number; readonly changed: number };
}
