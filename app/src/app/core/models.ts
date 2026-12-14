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
  readonly status: 'running' | 'done' | 'error' | 'cancelled';
  readonly verdict: Verdict | '';
  readonly scores: Scores;
  readonly reasons: readonly string[];
  readonly report_dir: string;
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
  readonly max_improve_attempts: number;
  readonly maker: string;
  readonly maker_model: string;
}

export interface EngineEvent {
  readonly event: string;
  readonly data: Readonly<Record<string, unknown>> & {
    readonly job?: string;
    readonly subject?: string;
  };
}
