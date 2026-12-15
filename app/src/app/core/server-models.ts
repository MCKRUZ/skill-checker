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
  readonly changes: readonly ServerChange[];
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
