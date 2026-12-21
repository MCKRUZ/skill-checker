import { describe, expect, it } from 'vitest';
import { HookCard, HookExplainStatus } from '../../core/hook-models';
import {
  BOARD_COLUMNS,
  canExplain,
  cardTitle,
  cardsIn,
  explainText,
  progressOf,
  verdictText,
  verdictTone,
  whenText,
  whoseText,
} from './hook-board-words';

export function card(over: Partial<HookCard> = {}): HookCard {
  return {
    id: 'f#SessionStart#0#0',
    group: 'unreviewed',
    event: 'SessionStart',
    matcher: '',
    type: 'command',
    command: 'python ~/.claude/hooks/start.py',
    detail: '',
    purpose: '',
    script: 'C:/h/.claude/hooks/start.py',
    scope: 'user',
    project_name: '',
    plugin: '',
    file: 'C:/h/.claude/settings.json',
    group_index: 0,
    index: 0,
    version: 'v1',
    reasons: [],
    verdict: '',
    verdict_line: '',
    kept_reason: '',
    can_turn_off: true,
    aside_id: '',
    ...over,
  };
}

function status(over: Partial<HookExplainStatus> = {}): HookExplainStatus {
  return {
    enabled: true,
    limit_usd: 10,
    spent_today_usd: 0,
    room_today: true,
    waiting: 0,
    job: null,
    ...over,
  };
}

describe('the review board', () => {
  it('should order its columns from what needs you to what you settled', () => {
    expect(BOARD_COLUMNS.map((c) => c.id)).toEqual(['look', 'unreviewed', 'kept', 'off']);
  });

  it('should put each card in its own column only', () => {
    const cards = [card({ id: 'a', group: 'look' }), card({ id: 'b', group: 'kept' })];
    expect(cardsIn(cards, 'look').map((c) => c.id)).toEqual(['a']);
    expect(cardsIn(cards, 'off')).toEqual([]);
  });

  it('should name a card by its author’s words first, then its script, then its command', () => {
    expect(cardTitle(card({ purpose: 'Loads lessons' }))).toBe('Loads lessons');
    expect(cardTitle(card())).toBe('start.py');
    expect(cardTitle(card({ script: '', command: 'echo done' }))).toBe('echo done');
    expect(cardTitle(card({ script: '', command: '', text: 'Is it safe?' }))).toBe('Is it safe?');
  });

  it('should say when it runs, with the tools it is limited to', () => {
    expect(whenText(card({ event: 'PreToolUse', matcher: 'Bash' }))).toMatch(/· Bash$/);
    expect(whenText(card({ event: 'PreToolUse', matcher: '*' }))).not.toContain('·');
  });

  it('should say whose it is', () => {
    expect(whoseText(card())).toBe('Yours');
    expect(whoseText(card({ scope: 'plugin', plugin: 'vercel' }))).toBe('vercel');
    expect(whoseText(card({ scope: 'local', project_name: 'app' }))).toBe(
      'app, this computer only',
    );
    expect(whoseText(card({ aside_id: 'x', scope: '' }))).toBe('Set aside by skillcheck');
  });

  it('should not repeat a verdict the card already gives as a reason', () => {
    const line = 'Verdict: review, it loads a folder that is gone.';
    expect(verdictText(card({ verdict_line: line, reasons: [line] }))).toBe('');
    expect(verdictText(card({ verdict_line: 'Verdict: keep, it works.' }))).toBe(
      'Verdict: keep, it works.',
    );
    expect(verdictText(card())).toBe('Claude hasn’t explained it yet.');
    expect(verdictText(card({ aside_id: 'x' }))).toBe('');
  });

  it('should show a doubtful verdict as a warning', () => {
    expect(verdictTone(card({ verdict: 'keep' }))).toBe('good');
    expect(verdictTone(card({ verdict: 'not_needed' }))).toBe('warn');
    expect(verdictTone(card())).toBe('quiet');
  });
});

describe('explaining every hook on its own', () => {
  it('should show the run’s progress and spend against the day’s cap', () => {
    const s = status({ waiting: 40, job: { id: 'j', progress: {} } });
    expect(explainText(s, { done: 3, total: 40, spent_usd: 0.12 }, true)).toBe(
      'Claude is explaining your hooks: 3 of 40 · $0.12 so far, up to $10.00 a day.',
    );
    expect(explainText(s, null, true)).toContain('starting');
  });

  it('should say when every hook is explained', () => {
    expect(explainText(status(), null, true)).toContain('explained every hook');
  });

  it('should say a used-up day before anything else, since nothing more happens today', () => {
    const s = status({ waiting: 5, room_today: false, enabled: false });
    expect(explainText(s, null, false)).toContain('used up, so they go tomorrow');
    expect(canExplain(s)).toBe(false);
  });

  it('should say when it is off, and when it is waiting for the logs', () => {
    expect(explainText(status({ waiting: 1, enabled: false }), null, true)).toContain(
      '1 hook waits',
    );
    expect(explainText(status({ waiting: 2, enabled: false }), null, true)).toContain(
      'off in Settings',
    );
    expect(explainText(status({ waiting: 2 }), null, false)).toContain('once Claude Code’s logs');
  });

  it('should offer Explain now only when it can do something', () => {
    expect(canExplain(status({ waiting: 3 }))).toBe(true);
    expect(canExplain(status())).toBe(false);
    expect(canExplain(status({ waiting: 3, job: { id: 'j', progress: {} } }))).toBe(false);
    expect(canExplain(null)).toBe(false);
  });

  it('should read progress from a job event, and nothing from another kind', () => {
    expect(progressOf({ text: 'x', done: 1, total: 9, spent_usd: 0.05 })).toEqual({
      done: 1,
      total: 9,
      spent_usd: 0.05,
    });
    expect(progressOf({ text: 'Starting' })).toBeNull();
  });
});
