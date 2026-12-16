import { describe, expect, it } from 'vitest';
import { InsightOutcomes, JudgedSession, OutcomeGroup } from '../../core/insight-models';
import {
  counted,
  outcomeText,
  outcomeTone,
  outcomesLine,
  plainLabel,
  reportAgeDays,
  reportDate,
} from './insight-words';

export function judged(over: Partial<JudgedSession> = {}): JudgedSession {
  return {
    goal: 'Fix the build',
    summary: 'The build was fixed and pushed.',
    outcome: 'fully_achieved',
    helpfulness: 'very_helpful',
    session_type: 'single_task',
    success: 'good_debugging',
    friction_detail: '',
    friction: {},
    satisfaction: { likely_satisfied: 1 },
    goals: { bug_fix: 1 },
    ...over,
  };
}

function group(outcome: string, sessions: number, cost: number, costed = sessions): OutcomeGroup {
  return { outcome, sessions, costed, cost, tokens: 1000 };
}

export function outcomes(over: Partial<InsightOutcomes> = {}): InsightOutcomes {
  return {
    judged: 50,
    unreadable: [],
    costed: 50,
    worked: 45,
    missed_cost: 123.4,
    groups: [
      group('fully_achieved', 35, 900),
      group('mostly_achieved', 10, 300),
      group('partially_achieved', 4, 100),
      group('not_achieved', 1, 0, 0),
    ],
    friction: [
      { kind: 'buggy_code', sessions: 13 },
      { kind: 'wrong_approach', sessions: 11 },
    ],
    report_at: '2026-12-16T11:43:15',
    ...over,
  };
}

describe('insight words', () => {
  it('should name each outcome plainly and colour it by whether the work got done', () => {
    expect(outcomeText('fully_achieved')).toBe('Done as asked');
    expect(outcomeText('not_achieved')).toBe('Not done');
    expect(outcomeText('abandoned_midway'), 'an outcome it does not know').toBe('Abandoned midway');
    expect(outcomeTone('mostly_achieved')).toBe('good');
    expect(outcomeTone('partially_achieved')).toBe('warning');
    expect(outcomeTone('not_achieved')).toBe('critical');
    expect(outcomeTone('abandoned_midway')).toBe('unknown');
  });

  it('should turn a field key into words', () => {
    expect(plainLabel('buggy_code')).toBe('Buggy code');
    expect(plainLabel('')).toBe('');
  });

  it('should list counts largest first, ties by name', () => {
    expect(counted({ wrong_approach: 1, buggy_code: 3, a_tie: 1 })).toEqual([
      { label: 'Buggy code', n: 3 },
      { label: 'A tie', n: 1 },
      { label: 'Wrong approach', n: 1 },
    ]);
  });

  it('should date a report and say how old it is in whole days', () => {
    expect(reportDate('2026-12-16T11:43:15')).toBe('Dec 16, 2026 at 11:43');
    expect(reportAgeDays('2026-12-16T11:43:15', new Date(2026, 11, 16, 20, 0))).toBe(0);
    expect(reportAgeDays('2026-11-01T09:00:00', new Date(2026, 11, 16, 8, 0))).toBe(45);
  });

  it('should say how many judged sessions worked and what the rest cost', () => {
    expect(outcomesLine(outcomes())).toBe(
      'Of 50 sessions /insights judged, 45 were done fully or mostly as asked. ' +
        'The 5 that were not cost $123 at API prices; 1 of them has no replies on record, so its cost is not in that.',
    );
  });

  it('should say when some of the sessions that did not work have no cost on record', () => {
    const o = outcomes({
      groups: [group('fully_achieved', 2, 10), group('not_achieved', 3, 4, 1)],
    });
    expect(outcomesLine({ ...o, judged: 5, worked: 2, missed_cost: 4 })).toBe(
      'Of 5 sessions /insights judged, 2 were done fully or mostly as asked. ' +
        'The 3 that were not cost $4.00 at API prices; 2 of them have no replies on record, so their cost is not in that.',
    );
  });

  it('should not claim a cost when every judged session worked', () => {
    const o = outcomes({
      judged: 2,
      worked: 2,
      missed_cost: 0,
      groups: [group('fully_achieved', 2, 10)],
    });
    expect(outcomesLine(o)).toBe(
      'Of 2 sessions /insights judged, all 2 were done fully or mostly as asked.',
    );
  });
});
