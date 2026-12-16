/** Shapes the engine sends for the Memory & rules page; they mirror skillcheck/service/memory.py. */

/** A CLAUDE.md file, a rule file, or Claude's own notes (auto memory). */
export type MemoryKind = 'memory' | 'rule' | 'auto';

/** Your organization's, yours, a project's, or a project's file for this computer only. */
export type MemoryScope = 'managed' | 'user' | 'project' | 'local';

export interface MemoryImport {
  /** As written after the @. */
  readonly path: string;
  readonly found: boolean;
  /** Written with backslashes, which Claude Code doesn't load on Windows. */
  readonly backslash: boolean;
}

/** One file Claude Code reads into a session, read live. */
export interface MemoryItem {
  readonly kind: MemoryKind;
  /** The file's name, or a rule's path inside its rules folder. */
  readonly name: string;
  readonly file: string;
  readonly scope: MemoryScope;
  readonly project: string;
  readonly project_name: string;
  readonly lines: number;
  /** An estimate of what the part that loads takes in each session. */
  readonly tokens: number;
  /** A rule's file patterns: it loads only when Claude works with matching files. Empty: every session. */
  readonly paths: readonly string[];
  readonly imports: readonly MemoryImport[];
  readonly problems: readonly string[];
  /** Auto memory: its other note files, read when needed. */
  readonly topics: number;
  /** Why it doesn't load although it is there; '' when it does. */
  readonly off: '' | 'excluded' | 'auto_memory_off';
  /** Your organization's files are only shown. */
  readonly editable: boolean;
}

export interface MemoryAside {
  readonly id: string;
  readonly name: string;
  readonly file: string;
  readonly at: string;
}

export interface MemoryList {
  readonly items: readonly MemoryItem[];
  readonly aside: readonly MemoryAside[];
  readonly folder: string;
}
