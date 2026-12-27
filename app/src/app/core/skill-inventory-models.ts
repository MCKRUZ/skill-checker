import { SkillUsage, SkillWhere, SwitchChange, SwitchInfo, Verdict } from './models';

/**
 * Skills that switch together: a suite (a skill whose folder holds other skills), a pack (the skills one
 * installer brought from one repo) or a plugin.
 */
export interface SkillSetInfo {
  readonly kind: 'suite' | 'pack' | 'plugin';
  /** The lead skill's name, the pack's owner/repo, or the plugin's name. */
  readonly title: string;
  /** A suite's lead skill; null for a pack or plugin. */
  readonly lead: string | null;
  /** The plugin's id (name@marketplace); '' for the rest. */
  readonly plugin: string;
  /** Every skill in it, the lead too. */
  readonly count: number;
}

/** Where a set is on now, and which of its skills move with it. */
export interface SetWhere extends SkillWhere, SkillSetInfo {
  /** False for a plugin: Claude Code has no user-only for one. */
  readonly user_only: boolean;
  /** What the set is everywhere, where the picker starts when it is off in some places and user-only in others. */
  readonly start_rest: 'off' | 'user';
  /** The only project a project's own plugin can be on in; '' for the rest. */
  readonly own_project: string;
  /** Every skill but the lead; `follows` when it is set the same way as the set, so it moves with it. */
  readonly members: readonly {
    readonly ref: string;
    readonly name: string;
    readonly follows: boolean;
  }[];
  readonly changes: readonly SwitchChange[];
}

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
/** The whole description, part of it, the name alone, or not in the list. */
export type Listed = 'full' | 'cut' | 'name' | '';

/** The list of skills a recent chat showed Claude, from Claude Code's own log. */
export interface SkillListing {
  readonly seen_at: string;
  readonly project_name: string;
  /** The size of the whole list. */
  readonly tokens: number;
  readonly skills: number;
  readonly full: number;
  readonly cut: number;
  readonly name_only: number;
  /** Skills from claude.ai connectors, which take room in the list in every chat. */
  readonly connector: number;
}

export interface InventorySkill {
  /** Where Claude Code finds it: the same identity its copy on the board was imported under. */
  readonly ref: string;
  readonly name: string;
  /** From its SKILL.md, cut to 300 characters; the skill's own page has the rest. */
  readonly description: string;
  /** An estimate of what its name and description take in every session where it loads. */
  readonly tokens: number;
  /** Only the user can start it (its own disable-model-invocation, or switched to user-only), so Claude never sees it. */
  readonly hidden: boolean;
  /** How much of it the newest chat's list showed Claude; '' when it wasn't in that list. */
  readonly listed: Listed;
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
  /** Claude Code's own switch (on, off or user-only) for a personal or project skill; null for plugin and Claude.ai skills. */
  readonly switch: SwitchInfo | null;
  /** The suite, pack or plugin it switches with; null when it switches alone. */
  readonly set: SkillSetInfo | null;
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
  /** null when no chat's log has a list. */
  readonly listing: SkillListing | null;
}
