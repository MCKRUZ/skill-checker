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
