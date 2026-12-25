/** Shapes the engine sends for the Profiles page; they mirror skillcheck/service/profiles.py. */

export type ProfileKind = 'skill' | 'plugin' | 'server';

/** One switch a profile holds: which one, and whether the profile wants it on, off or (a skill) user-only. */
export interface ProfileItem {
  readonly kind: ProfileKind;
  /** The skill's name, the plugin's id, or the server's key. */
  readonly name: string;
  readonly on: boolean;
  /** Only for a skill that isn't on: hidden from Claude, but typing its name still runs it. */
  readonly user_only: boolean;
}

/** A switch as the detail shows it: how it is now, and whether applying would change it. */
export interface ProfileItemView extends ProfileItem {
  readonly label: string;
  /** 'on', 'off', 'user' (user-only), 'mixed' (a server on in some projects only), or null when it can't be found now. */
  readonly now: 'on' | 'off' | 'user' | 'mixed' | null;
  readonly change: boolean;
}

export interface ProfileSummary {
  readonly id: string;
  readonly name: string;
  /** 'everywhere' or a project's folder. */
  readonly scope: string;
  readonly place: string;
  readonly counts: Readonly<Record<ProfileKind, number>>;
  readonly created_at: string;
  readonly updated_at: string;
  readonly applied_at: string | null;
  /** The last apply, while it can still be undone. */
  readonly last_batch: string | null;
}

export interface ProfileView extends ProfileSummary {
  readonly items: readonly ProfileItemView[];
  /** Saved from now: servers on in some projects and off in others, which a profile can't hold. */
  readonly left_out?: readonly string[];
}

export interface ProfileProject {
  readonly path: string;
  readonly name: string;
}

export interface ProfileList {
  readonly profiles: readonly ProfileSummary[];
  readonly projects: readonly ProfileProject[];
}

/** One switch applying would make, or why it can't be made. */
export interface ProfileChange {
  readonly kind: ProfileKind;
  readonly name: string;
  readonly label: string;
  readonly on: boolean;
  readonly user_only: boolean;
  readonly allowed: boolean;
  readonly reason: string;
  readonly steps: readonly string[];
}

export interface ProfilePreview {
  readonly profile_id: string;
  readonly changes: readonly ProfileChange[];
  /** Switches the profile holds that can't be found now. */
  readonly missing: readonly string[];
}

/** What an apply job returns when it finishes. */
export interface ProfileApplied {
  readonly batch: string;
  readonly changed: number;
  readonly skipped: readonly { readonly label: string; readonly reason: string }[];
  readonly text: string;
}
