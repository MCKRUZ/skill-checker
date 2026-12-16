/** Shapes the engine sends for the Agents and Commands pages; they mirror skillcheck/service/parts.py. */

export type PartKind = 'agents' | 'commands';

/** Yours (every project), one project's own, or a plugin's. */
export type PartScope = 'user' | 'project' | 'plugin';

export type FieldValue = string | number | boolean | readonly string[];

/** One agent or command file Claude Code can load. */
export interface PartInfo {
  readonly kind: PartKind;
  /** What Claude Code calls it ('' for an agent file without a name, which it doesn't load). */
  readonly name: string;
  readonly description: string;
  /** An estimate of what its name and description take in every session where it loads. */
  readonly tokens: number;
  readonly file: string;
  readonly scope: PartScope;
  readonly project: string;
  readonly project_name: string;
  readonly plugin: string;
  /** For a plugin's file: whether the plugin is on, and the projects where it is switched the other way. */
  readonly plugin_on: boolean | null;
  readonly plugin_differs: readonly string[];
  /** The rest of its frontmatter (model, tools, …). */
  readonly fields: Readonly<Record<string, FieldValue>>;
  /** Why it won't load as it should, in plain words. */
  readonly problems: readonly string[];
  /** What runs instead: a project's own agent, or a skill with the command's name. */
  readonly replaced_by: '' | 'project' | 'skill';
  /** The projects where that happens; empty when it happens everywhere (or nowhere). */
  readonly replaced_in: readonly string[];
  /** A plugin's files are only shown: its next update would put them back. */
  readonly editable: boolean;
}

export interface PartAside {
  readonly id: string;
  readonly name: string;
  readonly file: string;
  readonly at: string;
}

export interface PartList {
  readonly items: readonly PartInfo[];
  readonly aside: readonly PartAside[];
  readonly folder: string;
}

/** One change skillcheck made to a file: an edit, or setting it aside. */
export interface FileChange {
  readonly id: string;
  readonly kind: string;
  readonly action: 'edit' | 'aside';
  readonly name: string;
  readonly file: string;
  readonly moved_to: string;
  readonly at: string;
  readonly undone_at: string | null;
}

/** A file opened for editing: its text, the version it was read at, and skillcheck's changes to it. */
export interface PartFile {
  readonly text: string;
  readonly version: string;
  readonly history: readonly FileChange[];
}
