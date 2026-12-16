/** What Claude Code's /insights wrote, read where it left it (engine: skillcheck/service/insights.py). */

/** One session as /insights judged it. Never what was typed. */
export interface JudgedSession {
  readonly goal: string;
  readonly summary: string;
  readonly outcome: string;
  readonly helpfulness: string;
  readonly session_type: string;
  readonly success: string;
  readonly friction_detail: string;
  readonly friction: Readonly<Record<string, number>>;
  readonly satisfaction: Readonly<Record<string, number>>;
  readonly goals: Readonly<Record<string, number>>;
}

export interface InsightReport {
  readonly file: string;
  /** When /insights wrote it, local time, YYYY-MM-DDTHH:MM:SS. */
  readonly at: string;
  readonly path: string;
  readonly bytes: number;
}

export interface InsightReports {
  readonly folder: string;
  /** Newest first. */
  readonly reports: readonly InsightReport[];
}

export interface InsightReportPage {
  readonly file: string;
  readonly at: string;
  readonly path: string;
  readonly html: string;
}

export interface OutcomeGroup {
  readonly outcome: string;
  readonly sessions: number;
  /** Sessions with replies on record, whose cost is in `cost`. */
  readonly costed: number;
  readonly cost: number;
  readonly tokens: number;
}

export interface InsightOutcomes {
  readonly judged: number;
  readonly unreadable: readonly string[];
  readonly costed: number;
  /** Sessions done fully or mostly as asked. */
  readonly worked: number;
  /** Dollars at API prices of the sessions that were not. */
  readonly missed_cost: number;
  readonly groups: readonly OutcomeGroup[];
  readonly friction: readonly { readonly kind: string; readonly sessions: number }[];
  readonly report_at: string;
}
