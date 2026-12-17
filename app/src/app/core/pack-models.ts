/** Skill packs: skills the `skills` installer put on this computer, grouped by the repo they came from. */
export interface PackSkill {
  readonly name: string;
  /** Its shared copy is on disk. */
  readonly copy: boolean;
  /** Claude Code loads it. */
  readonly in_claude: boolean;
  readonly runs: number;
}

export interface Pack {
  readonly repo: string;
  readonly skills: readonly PackSkill[];
}

/** One removal that can still be put back. */
export interface PackRemoval {
  readonly id: string;
  readonly repo: string;
  readonly names: readonly string[];
  readonly agents: readonly string[];
  readonly backup: string;
  readonly at: string;
}

export interface PackList {
  /** Node and npx are there, so the installer can run. */
  readonly installer_ready: boolean;
  readonly installer: string;
  readonly packs: readonly Pack[];
  readonly removed: readonly PackRemoval[];
}

export interface PackRemoved {
  readonly change_id: string;
  readonly removed: readonly string[];
  /** Names the installer didn't fully remove, with what is left of each. */
  readonly left: readonly { readonly name: string; readonly parts: readonly string[] }[];
  readonly backup: string;
  readonly error: string;
}

export interface PackPutBack {
  readonly back: readonly string[];
  readonly missing: readonly string[];
  readonly error: string;
}
