import { describe, expect, it } from 'vitest';
import {
  DayTotal,
  ProjectTotal,
  SessionDetail,
  SessionPage,
  TokenOverview,
  TokenState,
  TokenTotal,
} from '../../core/token-models';
import {
  breakdown,
  busiestHour,
  bytesText,
  cacheShare,
  dayLabel,
  dollars,
  everyDay,
  hourLabel,
  lasted,
  modelName,
  percent,
  projectName,
  sessionName,
  shortDollars,
  tokenCount,
  unpricedNote,
} from './usage-words';

export function total(over: Partial<TokenTotal> = {}): TokenTotal {
  return {
    input: 1000,
    output: 20_000,
    cache_read: 900_000,
    cache_5m: 50_000,
    cache_1h: 29_000,
    tokens: 1_000_000,
    replies: 40,
    cost: 12.5,
    unpriced: 0,
    ...over,
  };
}

export function day(d: string, over: Partial<TokenTotal> = {}): DayTotal {
  return { day: d, ...total(over) };
}

export function overview(over: Partial<TokenOverview> = {}): TokenOverview {
  return {
    days: 30,
    total: total(),
    agent_tokens: 250_000,
    agent_cost: 2,
    sessions: 3,
    projects: 2,
    first: '2026-12-01T10:00:00Z',
    last: '2026-12-15T10:00:00Z',
    by_model: [
      { model: 'claude-opus-5-5', ...total({ cost: 12 }) },
      { model: 'claude-haiku-4-5-20251001', ...total({ cost: 0.5, tokens: 1000 }) },
    ],
    by_day: [day('2026-12-14', { cost: 4 }), day('2026-12-15', { cost: 8.5 })],
    by_hour: Array.from({ length: 24 }, (_, hour) => ({
      hour,
      ...total({ replies: hour === 10 ? 30 : 1 }),
    })),
    prices_as_of: '2026-12-16',
    ...over,
  };
}

export function state(over: Partial<TokenState> = {}): TokenState {
  return {
    last_scan: '2026-12-16T09:00:00-05:00',
    logs: 6009,
    bytes: 13_860_000_000,
    unread_bytes: 0,
    replies: 40,
    prices_as_of: '2026-12-16',
    prices_url: 'https://platform.claude.com/docs/en/about-claude/pricing',
    ...over,
  };
}

export function sessionPage(): SessionPage {
  return {
    total: 2,
    offset: 0,
    page_size: 50,
    sessions: [
      {
        session: 's2-abcdef-1234',
        title: '',
        project: 'C:/work/beta',
        name: '',
        first: '2026-12-15T08:00:00Z',
        last: '2026-12-15T10:00:00Z',
        outcome: '',
        ...total({ cost: 3 }),
      },
      {
        session: 's1',
        title: 'Fix the build',
        project: 'C:/work/alpha',
        name: 'alpha',
        first: '2026-12-14T08:00:00Z',
        last: '2026-12-14T09:30:00Z',
        outcome: 'not_achieved',
        ...total({ cost: 9.5 }),
      },
    ],
  };
}

export function sessionDetail(over: Partial<SessionDetail> = {}): SessionDetail {
  return {
    session: 's2-abcdef-1234',
    title: '',
    project: 'C:/work/beta',
    name: '',
    first: '2026-12-15T08:00:00Z',
    last: '2026-12-15T10:00:00Z',
    total: total({ cost: 3 }),
    agent_tokens: 0,
    agent_cost: 0,
    by_model: [{ model: 'claude-opus-5-5', ...total({ cost: 3 }) }],
    by_day: [day('2026-12-15')],
    skills: [{ name: 'tdd', kind: 'claude', at: '2026-12-15T09:00:00Z' }],
    prices_as_of: '2026-12-16',
    judged: null,
    ...over,
  };
}

export function projectRows(): ProjectTotal[] {
  return [
    {
      project: 'C:/work/alpha',
      name: 'alpha',
      sessions: 2,
      last: '2026-12-15T10:00:00Z',
      ...total({ cost: 9 }),
    },
    { project: '', name: '', sessions: 1, last: '2026-12-14T10:00:00Z', ...total({ cost: 1 }) },
  ];
}

describe('usage words', () => {
  it('should say dollars the way a person reads them', () => {
    expect(dollars(0)).toBe('$0');
    expect(dollars(0.004)).toBe('under 1¢');
    expect(dollars(12.5)).toBe('$12.50');
    expect(dollars(1769.65)).toBe('$1,770');
    expect(shortDollars(0.42)).toBe('42¢');
    expect(shortDollars(42.4)).toBe('$42');
    expect(shortDollars(1769.65)).toBe('$1.8K');
  });

  it('should shorten big counts and sizes', () => {
    expect(tokenCount(950)).toBe('950');
    expect(tokenCount(4_646_793_527)).toBe('4.6B');
    expect(bytesText(13_860_000_000)).toBe('13.9 GB');
    expect(bytesText(933_000_000)).toBe('933 MB');
  });

  it('should name models plainly and leave unknown ids as logged', () => {
    expect(modelName('claude-opus-5-5')).toBe('Opus 5.5');
    expect(modelName('claude-haiku-4-5-20251001')).toBe('Haiku 4.5');
    expect(modelName('claude-opus-5')).toBe('Opus 5');
    expect(modelName('claude-3-5-haiku-20241022')).toBe('claude-3-5-haiku-20241022');
  });

  it('should split a total into the kinds of token, and say how much came from the cache', () => {
    const t = total();
    expect(breakdown(t).map((k) => k.value)).toEqual([900_000, 79_000, 1000, 20_000]);
    expect(cacheShare(t)).toBe('92%');
    expect(percent(1, 1000)).toBe('under 1%');
    expect(unpricedNote(t)).toBe('');
    expect(unpricedNote(total({ unpriced: 7 }))).toBe(
      '7 tokens from models without a listed price are not in the cost.',
    );
  });

  it('should fill in the quiet days, so a gap in the chart is a real day', () => {
    const today = new Date(2026, 11, 16);
    const days = everyDay([day('2026-12-14', { cost: 4 })], 7, today);
    expect(days.map((d) => d.day)).toEqual([
      '2026-12-10',
      '2026-12-11',
      '2026-12-12',
      '2026-12-13',
      '2026-12-14',
      '2026-12-15',
      '2026-12-16',
    ]);
    expect(days.map((d) => d.cost)).toEqual([0, 0, 0, 0, 4, 0, 0]);
    expect(everyDay([day('2026-12-14')], 0, today).map((d) => d.day)).toEqual([
      '2026-12-14',
      '2026-12-15',
      '2026-12-16',
    ]);
    expect(everyDay([], 0, today)).toEqual([]);
  });

  it('should label days, hours, sessions, projects and how long a session ran', () => {
    expect(dayLabel('2026-12-05')).toBe('Dec 5');
    expect(hourLabel(0)).toBe('12 am');
    expect(hourLabel(13)).toBe('1 pm');
    expect(busiestHour(overview().by_hour)?.hour).toBe(10);
    expect(busiestHour([])).toBeNull();
    expect(sessionName({ title: '', session: 's2-abcdef-1234' })).toBe('Session s2-abcde');
    expect(sessionName({ title: 'Fix the build', session: 's1' })).toBe('Fix the build');
    expect(projectName({ project: 'C:\\work\\beta', name: '' })).toBe('beta');
    expect(projectName({ project: '', name: '' })).toBe('No project folder');
    expect(lasted('2026-12-15T08:00:00Z', '2026-12-15T10:00:00Z')).toBe('2.0 h');
    expect(lasted('2026-12-15T08:00:00Z', '2026-12-15T08:00:20Z')).toBe('under a minute');
  });
});
