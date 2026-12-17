import { SkillUsage, SwitchInfo, Verdict } from './models';

/** Who made a skill: you, someone it was downloaded from, a likely download, or not known yet. */
export type MadeKind = 'made' | 'downloaded' | 'probably' | 'unchecked' | 'unknown';

export interface SkillMade {
  readonly kind: MadeKind;
  /** owner/repo, a plugin's name, or '' when there is none. */
  readonly source: string;
  readonly url: string;
  /** One sentence on how skillcheck knows. */
  readonly reason: string;
  /** Set by hand in skillcheck; a new lookup never changes it. */
  readonly by_hand: boolean;
}

/** One skill Claude Code loads on this computer now, read live, with what skillcheck knows about it. */
export interface InventorySkill {
  /** Where Claude Code finds it: the same identity its copy on the board was imported under. */
  readonly ref: string;
  readonly name: string;
  /** From its SKILL.md, cut to 300 characters; the skill's own page has the rest. */
  readonly description: string;
  /** An estimate of what its name and description take in every session where it loads. */
  readonly tokens: number;
  /** The folder holding its SKILL.md, as Claude Code reaches it. */
  readonly path: string;
  readonly applies: string;
  /** own, pack, link, project_link, project, plugin or claude_ai. */
  readonly via: string;
  readonly plugin: string;
  readonly repo: string;
  readonly linked_from: string;
  /** The project it belongs to, and that project's display name; '' for the rest. */
  readonly project: string;
  readonly project_name: string;
  /** Claude Code's own on/off switch for a personal or project skill; null for plugin and Claude.ai skills. */
  readonly switch: SwitchInfo | null;
  /** For a plugin's skill: whether its plugin is on, and the projects where the plugin is switched the other way. */
  readonly plugin_on: boolean | null;
  readonly plugin_differs: readonly string[];
  /** Its copy on the Workflow board; null when it isn't imported yet (then no check and no run count). */
  readonly board_id: string | null;
  readonly verdict: Verdict | null;
  readonly checked_at: string | null;
  readonly usage: SkillUsage | null;
  readonly made: SkillMade;
  /** Set when skillcheck installed it (Uninstall puts back what was there). */
  readonly install: {
    readonly id: string;
    readonly installed_at: string;
    readonly verdict: Verdict;
  } | null;
}

export interface SkillInventory {
  readonly skills: readonly InventorySkill[];
  /** The personal skills folder. */
  readonly folder: string;
  /** How many projects Claude Code has opened. */
  readonly projects: number;
}
