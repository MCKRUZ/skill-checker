/** One project Claude Code has opened, and what loads there (engine: projects.list). */
export interface ProjectInfo {
  readonly path: string;
  /** Its display name, told apart from every other project's. */
  readonly name: string;
  /** When Claude Code last wrote a session log for it (UTC, ISO); null when none is kept. */
  readonly last_used: string | null;
  /** Its own skills, by the name in each skill's file. */
  readonly skills: readonly string[];
  /** Personal skills switched off in this project only. */
  readonly skills_off: readonly string[];
  /** Your skills that are user-only here and not everywhere. */
  readonly skills_user: readonly string[];
  /** Your skills that are on here and not everywhere. */
  readonly skills_on: readonly string[];
  /** Plugins switched the other way here, with whether they are on here. */
  readonly plugins_differ: readonly { readonly id: string; readonly on: boolean }[];
  /** Plugins installed for this project only. */
  readonly plugins_own: readonly string[];
  /** Tool servers that start here. */
  readonly servers_on: readonly string[];
  /** Its CLAUDE.md files. */
  readonly memory: readonly string[];
  /** Its settings files (.claude/settings.json, settings.local.json, .mcp.json). */
  readonly settings: readonly string[];
}

export interface ProjectList {
  readonly projects: readonly ProjectInfo[];
  /** Your own CLAUDE.md, which loads in every project, when there is one. */
  readonly user_memory: readonly string[];
}
