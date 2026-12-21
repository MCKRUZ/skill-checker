/** The Your setup page, as the engine's setup.view sends it. */

export type SetupState = 'good' | 'warn' | 'bad' | 'unknown';

/** A safe change the page can make: previewed first, then made through the switch its own page uses. */
export interface SetupFix {
  readonly kind: 'hook_off' | 'connector_off' | 'server_off' | 'plugin_off';
  readonly label: string;
  readonly [key: string]: unknown;
}

/** What a press of Grade would do. Nothing is read or sent to work this out. */
export interface GradingEstimate {
  readonly enabled: boolean;
  readonly limit_usd: number;
  readonly ungraded: number;
  readonly each_usd: number;
  readonly per_run: number;
}

export type SetupRow = Readonly<Record<string, unknown>> & { readonly fix?: SetupFix | null };

export interface SetupItem {
  readonly id: string;
  readonly group: string;
  readonly title: string;
  readonly state: SetupState;
  readonly value: string;
  readonly why: string;
  /** What to do about it; empty unless the state is warn or bad. */
  readonly todo: string;
  /** measured | estimate | graded */
  readonly basis: string;
  readonly link: string;
  readonly fix: SetupFix | null;
  readonly rows: readonly SetupRow[];
  readonly grading?: GradingEstimate | null;
}

export interface SetupView {
  readonly groups: readonly { readonly id: string; readonly title: string }[];
  readonly items: readonly SetupItem[];
  readonly switched_off: readonly { readonly id: string; readonly title: string }[];
}

export interface SetupCheck {
  readonly id: string;
  readonly title: string;
}

export interface FixPreview {
  readonly allowed: boolean;
  readonly reason?: string;
  readonly steps?: readonly string[];
  readonly notes?: readonly string[];
}

/** A fix made now names the change to undo; one that runs as a job (servers, plugins) names the job. */
export interface FixDone {
  readonly undo?: { readonly route: string; readonly change_id: string };
  readonly job?: { readonly id: string };
}

export interface GradingDone {
  readonly graded: number;
  readonly spent_usd: number;
  readonly stopped_at_limit: boolean;
}
