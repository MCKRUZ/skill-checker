/** Shapes the engine sends for the Hooks page; they mirror skillcheck/service/hooks.py. */

/** Your settings, a project's shared or local settings, your organization's, or a plugin's. */
export type HookScope = 'user' | 'project' | 'local' | 'managed' | 'plugin';

export interface HookNote {
  /** 'problem': it fails or leaks; 'review': worth a look. */
  readonly level: 'problem' | 'review';
  readonly code: string;
  readonly text: string;
}

/** One hook, read live from the file that defines it. */
export interface HookInfo {
  readonly id: string;
  /** Claude Code's name for the moment it runs (PreToolUse, Stop, …). */
  readonly event: string;
  /** Which tools (or sources) it runs for; '' or '*' is all of them. */
  readonly matcher: string;
  readonly type: string;
  /** A command hook's command, with any key masked. */
  readonly command: string;
  /** The prompt, URL or tool of the other kinds, masked the same way. */
  readonly detail: string;
  readonly timeout: number | null;
  readonly async: boolean;
  readonly status_message: string;
  /** Its "if" condition. */
  readonly condition: string;
  readonly file: string;
  /** Where it sits in the event's list, and the version the engine read: a change names both. */
  readonly group: number;
  readonly index: number;
  readonly version: string;
  readonly scope: HookScope;
  readonly project: string;
  readonly project_name: string;
  readonly plugin: string;
  readonly plugin_on: boolean | null;
  readonly plugin_differs: readonly string[];
  readonly notes: readonly HookNote[];
  /** Yours or a project's, a command or prompt, and no key in it. */
  readonly editable: boolean;
  /** Its program and arguments are listed apart (`args`), so the one-line editor can't change it. */
  readonly exec_form: boolean;
  readonly can_turn_off: boolean;
  /** Why it is there, in its author's words (a key in them masked); '' when nothing says. */
  readonly purpose: string;
  readonly purpose_from: PurposeSource;
  /** The script it runs, when its command names one by path. */
  readonly script: string;
  /** The script's folder family, or the plugin it comes with; '' with no script. */
  readonly family: string;
}

/**
 * Where a hook's purpose comes from: the note at the top of its script, its prompt, its plugin's hook file or
 * description, or the text it shows while it runs.
 */
export type PurposeSource = 'script' | 'prompt' | 'hooks_file' | 'plugin' | 'status' | '';

/** A settings file that switches every hook off. */
export interface HooksDisabled {
  readonly file: string;
  readonly scope: HookScope;
  readonly project_name: string;
}

/** A hook skillcheck took out of its settings file, kept so it can be put back. */
export interface HookAside {
  readonly id: string;
  readonly event: string;
  readonly matcher: string;
  readonly file: string;
  readonly type: string;
  readonly text: string;
  readonly at: string;
}

export interface HookList {
  readonly hooks: readonly HookInfo[];
  readonly disabled_by: readonly HooksDisabled[];
  /** Your organization lets only its own hooks run. */
  readonly managed_only: boolean;
  readonly aside: readonly HookAside[];
}

/** What a change returns: never the settings themselves, since a command may hold a key. */
export interface HookChange {
  readonly change_id: string;
  readonly text: string;
}

/** What a hook's code suggests it does, from a read of its text (nothing is run); see skillcheck/hook_traits.py. */
export type HookTraitCode =
  'blocks' | 'adds_context' | 'network' | 'writes_files' | 'runs_programs' | 'reads_transcript';

export interface HookTrait {
  readonly code: HookTraitCode;
  /** The first line of the script (or command) it was seen on. */
  readonly line: number;
}

/** How long the hooks at a moment made Claude wait: the slowest hook of each moment, never their sum. */
export interface HookWait {
  readonly moments: number;
  readonly typical_ms: number;
  readonly worst_ms: number;
  /** True only after an answer, where Claude Code logs every hook; elsewhere it is a lower bound. */
  readonly exact: boolean;
}

/** The hook's moment over the last `days` days; see skillcheck/service/hook_moments.py. */
export interface HookMoment {
  /** How many times the moment came; null when the logs don't count it. */
  readonly happened: number | null;
  readonly wait: HookWait | null;
  readonly days: number;
}

export interface HookHistory {
  readonly file: { readonly created: string | null; readonly changed: string | null } | null;
  readonly git: { readonly first: string; readonly last: string; readonly commits: number } | null;
  /** When git says the hook was put into its settings file. */
  readonly added: string | null;
}

/** Claude's explanation, kept for the exact text it was asked about. */
export interface HookExplanation {
  readonly text: string;
  readonly cost_usd: number | null;
  readonly at: string;
  readonly model: string;
  /** From the answer's Verdict line; '' when it has none. */
  readonly verdict: HookVerdict;
}

export type HookVerdict = 'keep' | 'review' | 'not_needed' | '';

/** Something skillcheck checked about a hook on this PC, such as a folder it names that isn't there. */
export interface HookFinding {
  readonly code: string;
  readonly text: string;
}

/** One hook's side panel; see skillcheck/service/hook_detail.py. */
export interface HookDetail {
  readonly id: string;
  /** The script's whole opening note, keys masked; '' when it has none. */
  readonly note: string;
  readonly traits: readonly HookTrait[];
  readonly scan: {
    readonly read: boolean;
    /** Only the first part of a big script was read. */
    readonly cut: boolean;
    readonly script: string;
    /** Other scripts it names, which weren't read. */
    readonly hand_offs: readonly string[];
  };
  readonly history: HookHistory;
  readonly moment: HookMoment;
  /** False until skillcheck has read Claude Code's logs once. */
  readonly logs_read: boolean;
  /** What skillcheck checked on this PC that stays put; Claude is told these too. */
  readonly found: readonly HookFinding[];
  readonly explanation: HookExplanation | null;
  readonly can_explain: boolean;
  readonly why_not: string;
  readonly budget_usd: number;
}

export type HookReviewGroup = 'look' | 'unreviewed' | 'kept' | 'off';

/** One hook on the review board; see skillcheck/service/hook_review.py. */
export interface HookCard {
  readonly id: string;
  readonly group: HookReviewGroup;
  readonly event: string;
  readonly matcher: string;
  readonly type: string;
  readonly command: string;
  readonly detail: string;
  readonly purpose: string;
  readonly script: string;
  readonly scope: HookScope | '';
  readonly project_name: string;
  readonly plugin: string;
  readonly file: string;
  readonly group_index: number;
  readonly index: number;
  readonly version: string;
  /** Why it sits in "worth a look", in plain words. */
  readonly reasons: readonly string[];
  readonly verdict: HookVerdict;
  /** Claude's Verdict line as written; '' when it hasn't been explained. */
  readonly verdict_line: string;
  readonly kept_reason: string;
  readonly can_turn_off: boolean;
  /** For a hook skillcheck set aside: what Put back needs. */
  readonly aside_id: string;
  /** A set-aside hook's command or prompt. */
  readonly text?: string;
  /** Whether it has a slip with a free fix, or Claude's verdict says to review it. */
  readonly fix?: boolean;
}

export interface HookBoard {
  readonly hooks: readonly HookCard[];
  /** False until Claude Code's logs have been read whole: until then "never ran" isn't judged. */
  readonly logs_read: boolean;
}

/** Explain with Claude, run automatically; see skillcheck/service/hook_explainer.py. */
export interface HookExplainStatus {
  readonly enabled: boolean;
  readonly limit_usd: number;
  readonly spent_today_usd: number;
  /** False once one more ask wouldn't fit under today's cap: the rest wait for tomorrow. */
  readonly room_today: boolean;
  /** Hooks with no answer to their current text. */
  readonly waiting: number;
  readonly job: {
    readonly id: string;
    readonly progress: Readonly<Record<string, unknown>>;
  } | null;
}

/** A slip in a hook's settings that keeps it from working (skillcheck/hook_slips.py). Each has a free fix. */
export type HookSlipCode = 'matcher_rule' | 'unset_variable' | 'ms_timeout';

/** One free fix: the problem in plain words, and what the fix changes. */
export interface HookFixOption {
  readonly code: HookSlipCode;
  readonly text: string;
  readonly change: string;
  /** For a rule on Write or Edit: the other tool, so the hook can run after both. */
  readonly also?: { readonly tool: string; readonly rule: string };
}

/** The free fixes on offer for one hook; see skillcheck/service/hook_fixes.py. */
export interface HookFixOffer {
  readonly id: string;
  readonly version: string;
  /** False for plugin and managed hooks and hooks holding a key: the fixes are shown as advice only. */
  readonly fixable: boolean;
  readonly why_not: string;
  readonly fixes: readonly HookFixOption[];
}

/** The hook's settings before and after the fixes, keys masked. */
export interface HookFixPreview {
  readonly before: string;
  readonly after: string;
}

/** One trial run of a hook as a fix would leave it; see skillcheck/service/hook_try.py. */
export interface HookTrial {
  readonly exit_code: number;
  readonly seconds: number;
  readonly timed_out: boolean;
  /** Whether the hook changed the made-up file it was handed. */
  readonly changed: boolean;
  /** What it printed, cut short, keys masked. */
  readonly output: string;
  /** "a made-up sample.cs", or '' when it was handed no file. */
  readonly sample: string;
}

export interface HookScriptProposal {
  readonly name: string;
  readonly before: string;
  readonly after: string;
  /** The change line by line. */
  readonly diff: string;
}

/** Claude's proposed fix, checked by the engine; see skillcheck/service/hook_claude_fix.py. */
export interface HookClaudeProposal {
  readonly why: string;
  /** False when Claude looked and found nothing to change: there's nothing to apply. */
  readonly changes: boolean;
  readonly before: string;
  readonly after: string;
  readonly script: HookScriptProposal | null;
  readonly can_try: boolean;
  readonly try_note: string;
  readonly cost_usd: number | null;
  readonly at: string | null;
}

export interface HookClaudeFixStatus {
  readonly can_ask: boolean;
  readonly why_not: string;
  /** What one question usually costs. */
  readonly price_usd: number;
  readonly proposal: HookClaudeProposal | null;
  /** Why Claude's last fix for this hook as it is now was refused; '' when it wasn't. */
  readonly refused: string;
}

/** A fix applied: its settings change, and for Claude's fix, its script change; each can be undone. */
export interface HookFixDone {
  readonly text: string;
  readonly change_id: string;
  readonly script_change_id: string | null;
}
