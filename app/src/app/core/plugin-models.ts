/** Shapes the engine sends for the Plugins page; they mirror skillcheck/service/plugin_switch.py and
 * skillcheck/plugin_details.py. */
import { SwitchChange } from './models';

/**
 * Where a plugin is installed: every project on this computer (user), one project through its shared settings
 * (project), one project on this computer only (local), or synced from the Claude.ai account (account).
 */
export type PluginScope = 'user' | 'project' | 'local' | 'account';

/** A plugin Claude Code has installed, for the Plugins page. */
export interface PluginInfo {
  readonly id: string;
  readonly name: string;
  readonly marketplace: string;
  readonly synced: boolean;
  /** The project it is installed for, or '' when it is installed for every project. */
  readonly project: string;
  /** That project as the project pickers name it (ApplicationTemplate\src), or ''. */
  readonly project_name: string;
  readonly scope: PluginScope;
  readonly on: boolean;
  /** Projects where it is switched the other way. */
  readonly differs_in: readonly string[];
  /** Its skills on the board. */
  readonly skills: readonly { readonly id: string; readonly name: string }[];
  readonly skill_names: readonly string[];
  /** Why the switch may not hold everywhere; '' when there is nothing to warn about. */
  readonly warning: string;
  readonly changes: readonly SwitchChange[];
  readonly details: PluginDetails;
}

/** What a plugin is and what it adds to Claude Code, read from its own files ('' or [] when it doesn't say). */
export interface PluginDetails {
  readonly display_name: string;
  readonly description: string;
  readonly version: string;
  readonly author: string;
  readonly homepage: string;
  readonly repository: string;
  readonly license: string;
  readonly keywords: readonly string[];
  readonly category: string;
  /** Where its marketplace comes from (a GitHub repo, a URL) or the catalog a synced plugin came from. */
  readonly source: string;
  readonly installed_at: string;
  readonly updated_at: string;
  readonly folder: string;
  readonly skills: readonly NamedPart[];
  readonly commands: readonly NamedPart[];
  readonly agents: readonly NamedPart[];
  /** Events it runs code on, with the tools or patterns each matches. */
  readonly hooks: readonly {
    readonly event: string;
    readonly matchers: readonly string[];
    readonly count: number;
  }[];
  /** True when it changes Claude's interface (a mod) rather than hooking events. */
  readonly mod: boolean;
  /** Tool (MCP) servers: the command line or URL each runs. */
  readonly servers: readonly { readonly name: string; readonly runs: string }[];
  /** Settings it asks the user for. */
  readonly settings: readonly {
    readonly key: string;
    readonly title: string;
    readonly description: string;
  }[];
  /** Estimated tokens its skill, command and agent descriptions add to every session while it is on. */
  readonly context_tokens: number;
}

export interface NamedPart {
  readonly name: string;
  readonly description: string;
}
