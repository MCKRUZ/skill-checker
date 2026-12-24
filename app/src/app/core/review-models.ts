/** Shapes the engine sends for Review with Claude; they mirror skillcheck/service/instruction_review.py. */

export type Rec = 'keep' | 'change' | 'remove' | 'move' | 'new' | 'review';
export type Confidence = 'Verified' | 'High' | 'Moderate' | 'Low';
export type Choice = 'proposal' | 'keep' | 'remove' | 'discuss';

export interface ReviewScope {
  readonly id: string;
  readonly label: string;
}

export interface ReviewStep {
  readonly step: 'research' | 'review' | 'check';
  readonly model: string;
  readonly usd: number | null;
}

export interface ReviewEstimate {
  readonly scope: string;
  readonly files: number;
  readonly pieces: number;
  readonly steps: readonly ReviewStep[];
  readonly total_usd: number;
  readonly limit_usd: number;
  readonly model: string;
  readonly check_model: string;
  /** True when web research newer than 30 days is reused, so it costs nothing this time. */
  readonly research_kept: boolean;
}

export interface ReviewFileInfo {
  readonly name: string;
  readonly path: string;
  readonly loads: string;
  readonly under_review: boolean;
  readonly tokens: number;
  readonly lines: number;
}

/** A part of a file, from one heading to the next; joined in order they give the file back exactly. */
export interface Piece {
  readonly id: string;
  readonly file: string;
  readonly heading: string;
  readonly start: number;
  readonly end: number;
  readonly text: string;
  readonly tokens: number;
  readonly hash: string;
}

export interface Repeat {
  readonly text: string;
  readonly files: readonly string[];
  readonly pieces: readonly string[];
}

export interface Evidence {
  readonly source: string;
  readonly quote: string;
  /** Whether the quote really is in that file. */
  readonly found: boolean;
}

export interface CheckNote {
  readonly verdict: 'agree' | 'corrected' | 'disagree' | 'unchecked';
  readonly note: string;
  readonly by?: string;
  /** What the checker changed, as it was before. */
  readonly before?: Readonly<Record<string, unknown>>;
}

export interface TalkTurn {
  readonly note: string;
  readonly reply: string;
  readonly model: string;
  readonly at: string;
  readonly before: { readonly rec: Rec; readonly advice: string; readonly proposed: string };
}

export interface ReviewItem {
  readonly id: string;
  /** The piece it is about; empty for a new piece. */
  readonly piece: string;
  readonly rec: Rec;
  readonly title: string;
  readonly purpose: string;
  readonly why: string;
  readonly advice: string;
  readonly confidence: Confidence;
  readonly evidence: readonly Evidence[];
  readonly proposed: string;
  /** For move and new: the file it goes to. */
  readonly target: string;
  /** For new: the piece it goes after. */
  readonly after: string;
  readonly check?: CheckNote;
  readonly talk?: readonly TalkTurn[];
}

export interface ReviewResult {
  readonly summary: string;
  readonly items: readonly ReviewItem[];
  readonly free: {
    readonly files: readonly ReviewFileInfo[];
    readonly pieces: readonly Piece[];
    readonly repeats: readonly Repeat[];
    readonly every_session_tokens: number;
  };
  readonly checked: boolean;
  readonly check_note: string;
}

export interface Decision {
  readonly item: string;
  readonly choice: Choice;
  readonly note: string;
  readonly piece_hash: string;
  readonly at: string;
}

export interface ReviewRow {
  readonly id: string;
  readonly scope: string;
  readonly status: 'running' | 'done' | 'error' | 'cancelled';
  readonly model: string;
  readonly check_model: string;
  readonly at: string;
  readonly cost_usd: number | null;
  readonly error: string | null;
}

export interface ReviewView {
  readonly review: ReviewRow | null;
  readonly result?: ReviewResult | Record<string, never>;
  readonly decisions?: Readonly<Record<string, Decision>>;
  /** Files edited since the review read them. */
  readonly changed_files?: readonly string[];
  readonly applied?: {
    readonly at: string;
    readonly changes: readonly string[];
    readonly files: readonly string[];
    readonly undone_at?: string;
  } | null;
}

export interface ReviewPreview {
  readonly files: readonly {
    readonly name: string;
    readonly before: string;
    readonly after: string;
  }[];
}
