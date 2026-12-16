import { JudgedSession } from './insight-models';

/** Token use read from Claude Code's session logs, priced at API rates (engine: skillcheck/service/token_usage.py). */

/** The windows the engine accepts, in days; 0 is all time. */
export type DayRange = 7 | 30 | 90 | 365 | 0;

export interface TokenTotal {
  readonly input: number;
  readonly output: number;
  readonly cache_read: number;
  readonly cache_5m: number;
  readonly cache_1h: number;
  /** Every token above added together. */
  readonly tokens: number;
  readonly replies: number;
  /** Dollars at API prices, for the tokens whose model has a listed price. */
  readonly cost: number;
  /** Tokens of models with no listed price, left out of `cost`. */
  readonly unpriced: number;
}

export interface TokenState {
  readonly last_scan: string;
  readonly logs: number;
  readonly bytes: number;
  readonly unread_bytes: number;
  readonly replies: number;
  readonly prices_as_of: string;
  readonly prices_url: string;
}

export interface TokenBadge {
  readonly read: boolean;
  readonly cost: number;
  readonly tokens: number;
  readonly unpriced: number;
}

export interface ModelTotal extends TokenTotal {
  readonly model: string;
}

export interface DayTotal extends TokenTotal {
  /** Local date, YYYY-MM-DD. */
  readonly day: string;
}

export interface HourTotal extends TokenTotal {
  /** Local hour of the day, 0 to 23. */
  readonly hour: number;
}

export interface TokenOverview {
  readonly days: DayRange;
  readonly total: TokenTotal;
  readonly agent_tokens: number;
  readonly agent_cost: number;
  readonly sessions: number;
  readonly projects: number;
  readonly first: string;
  readonly last: string;
  readonly by_model: readonly ModelTotal[];
  readonly by_day: readonly DayTotal[];
  readonly by_hour: readonly HourTotal[];
  readonly prices_as_of: string;
}

export interface ProjectTotal extends TokenTotal {
  readonly project: string;
  readonly name: string;
  readonly sessions: number;
  readonly last: string;
}

export interface SessionRow extends TokenTotal {
  readonly session: string;
  readonly title: string;
  readonly project: string;
  readonly name: string;
  readonly first: string;
  readonly last: string;
  /** How /insights judged the session; '' when it did not. */
  readonly outcome: string;
}

export interface SessionPage {
  readonly total: number;
  readonly offset: number;
  readonly page_size: number;
  readonly sessions: readonly SessionRow[];
}

export interface SkillRun {
  readonly name: string;
  readonly kind: 'claude' | 'command';
  readonly at: string;
}

export interface SessionDetail {
  readonly session: string;
  readonly title: string;
  readonly project: string;
  readonly name: string;
  readonly first: string;
  readonly last: string;
  readonly total: TokenTotal;
  readonly agent_tokens: number;
  readonly agent_cost: number;
  readonly by_model: readonly ModelTotal[];
  readonly by_day: readonly DayTotal[];
  readonly skills: readonly SkillRun[];
  readonly prices_as_of: string;
  /** What /insights in Claude Code judged about this session, when it judged it. */
  readonly judged: JudgedSession | null;
}
