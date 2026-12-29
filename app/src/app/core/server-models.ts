/** Whether a tool (MCP) server starts in one project. A project missing from `states` does not define it. */
export type ServerState = 'on' | 'off' | 'pending' | 'rejected' | 'shadowed' | 'plugin_off';

export type ServerScope = 'user' | 'local' | 'project' | 'plugin';
export type ServerTransport = 'stdio' | 'http' | 'sse';
export type ServerAction = 'on' | 'off' | 'approve' | 'reject';

export interface ServerNote {
  readonly level: 'problem' | 'review';
  readonly code: string;
  readonly text: string;
}

/** One switch written to a settings file; rows of one apply share a `batch`. */
export interface ServerChange {
  readonly id: string;
  readonly section: 'mcp.off' | 'mcp.approved' | 'mcp.rejected';
  readonly name: string;
  readonly file: string;
  readonly project: string;
  readonly before: boolean;
  readonly after: boolean;
  readonly source: string;
  readonly texts: readonly string[];
  readonly at: string;
  readonly undone_at: string | null;
  readonly keys: readonly string[];
  readonly batch: string | null;
}

export type ServerTestStatus = 'ok' | 'failed' | 'needs_sign_in' | 'timed_out';

/** The last connection test. Token counts are estimates (about 4 characters per token), never exact. */
export interface ServerTest {
  readonly status: ServerTestStatus;
  readonly latency_ms: number;
  /** Already masked by the engine. */
  readonly error: string;
  readonly server_name: string;
  readonly server_version: string;
  readonly protocol_version: string;
  readonly tools: readonly { readonly name: string; readonly description: string }[];
  /** Tokens with tool search on: names plus server instructions. */
  readonly at_start: number;
  /** Tokens if every tool loads. */
  readonly all_tools: number;
  /** What it most likely adds at session start under Claude Code's current tool-search setting. */
  readonly loaded: number;
  readonly at: string;
  /** What the server says about itself. Tests saved before skillcheck kept it have none. */
  readonly instructions?: string;
  /** Claude's one sentence on what it does (only with Use LLM analysis on). */
  readonly summary?: string;
  /** Why Claude couldn't write that sentence. */
  readonly summary_error?: string;
}

/** Where a description of what a server does comes from. */
export type AboutSource = 'claude' | 'server' | 'package' | 'npm' | 'plugin';

/** One description of what a server does. `name` is the package or plugin; `shared` how many servers the plugin brings. */
export interface ServerAbout {
  readonly source: AboutSource;
  readonly text: string;
  readonly name?: string;
  readonly shared?: number;
}

/** `servers.test` starts nothing for an unapproved project server until the user confirms. */
export interface ServerTestConfirm {
  readonly needs_confirm: true;
  /** The exact command or URL, secrets masked. */
  readonly runs: string;
  readonly reason: string;
}

export interface Server {
  readonly key: string;
  readonly name: string;
  readonly scope: ServerScope;
  readonly plugin: string | null;
  readonly project: string | null;
  readonly source: string;
  readonly transport: ServerTransport;
  readonly command: string;
  /** Already masked by the engine. */
  readonly args: readonly string[];
  /** Already masked by the engine. */
  readonly url: string;
  readonly env_names: readonly string[];
  readonly header_names: readonly string[];
  readonly always_load: boolean;
  readonly states: Readonly<Record<string, ServerState>>;
  readonly notes: readonly ServerNote[];
  /** Matt chose to leave this project copy undecided; clears when the copy changes. */
  readonly left: boolean;
  readonly changes: readonly ServerChange[];
  /** Null until the server has been tested. */
  readonly test: ServerTest | null;
  /** What it does, best first: Claude's summary, its own words, its package's, its plugin's. Often empty. */
  readonly about: readonly ServerAbout[];
}

export interface ServerProject {
  readonly path: string;
  readonly name: string;
}

export interface ServersList {
  readonly servers: readonly Server[];
  readonly projects: readonly ServerProject[];
  /** The scope value that means "every project". */
  readonly everywhere: string;
  /** Use LLM analysis is on, so a test also asks Claude for a one-line summary. */
  readonly summaries: boolean;
}

export interface ServerPreview {
  readonly key: string;
  readonly action: ServerAction;
  readonly scope: string;
  readonly allowed: boolean;
  readonly reason: string;
  readonly steps: readonly string[];
  readonly notes: readonly string[];
  readonly projects: readonly {
    readonly project: string;
    readonly name: string;
    readonly before: ServerState;
    readonly after: ServerState;
  }[];
}
