/** Shapes the engine sends for the Permissions page; they mirror skillcheck/service/permissions.py. */

/** Your organization's settings, yours, or a project's shared or local settings file. */
export type PermissionScope = 'managed' | 'user' | 'project' | 'local';

/** Allowed without asking, always asks, or never allowed. */
export type RuleList = 'allow' | 'ask' | 'deny';

export interface RuleNote {
  /** 'problem': it does nothing or leaks a key; 'review': worth a look. */
  readonly level: 'problem' | 'review';
  readonly code: string;
  readonly text: string;
}

/** One rule, with any key in it masked. */
export interface RuleInfo {
  readonly rule: string;
  /** Where it sits in its list, and the version the engine read: removing it names both. */
  readonly index: number;
  readonly version: string;
  readonly notes: readonly RuleNote[];
}

/** A rule with notes, as the list sends it. */
export interface FlaggedRule extends RuleInfo {
  readonly list: RuleList;
}

interface FileBase {
  readonly file: string;
  readonly scope: PermissionScope;
  readonly project: string;
  readonly project_name: string;
  /** Yours or a project's: rules can be added and removed. */
  readonly editable: boolean;
  /** The mode Claude Code starts in ('' when the file doesn't set one). */
  readonly default_mode: string;
  readonly mode_notes: readonly RuleNote[];
  /** Folders outside the project Claude may read and change. */
  readonly directories: readonly string[];
  /** Other keys in the file's permissions section, by name only. */
  readonly other: readonly string[];
}

/** One settings file in the list: counts, and only the rules that have notes. */
export interface PermissionFileSummary extends FileBase {
  readonly counts: Readonly<Record<RuleList, number>>;
  readonly flagged: readonly FlaggedRule[];
}

/** One settings file with every rule. */
export interface PermissionFile extends FileBase {
  readonly rules: Readonly<Record<RuleList, readonly RuleInfo[]>>;
}

/** A change made on this page that can still be undone. */
export interface PermissionRecent {
  readonly change_id: string;
  readonly text: string;
  readonly file: string;
  readonly at: string;
}

export interface PermissionList {
  readonly files: readonly PermissionFileSummary[];
  readonly user_file: string;
  readonly recent: readonly PermissionRecent[];
}

/** What a change returns: never the settings themselves, since a rule may hold a key. */
export interface PermissionChange {
  readonly change_id: string;
  readonly text: string;
}
