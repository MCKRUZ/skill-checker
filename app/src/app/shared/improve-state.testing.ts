import { ImproveBrief, ImproveState } from '../core/models';

export const brief = (number: number, verdict: ImproveBrief['verdict']): ImproveBrief => ({
  id: `v${number}`,
  number,
  verdict,
});

/** A skill never improved, for specs that need a skill; `over` makes it another case. */
export function improveState(over: Partial<ImproveState> = {}): ImproveState {
  return {
    state: 'open',
    why: '',
    yours: brief(1, 'REVIEW'),
    offered: null,
    at: '',
    cost_usd: null,
    summary: '',
    ...over,
  };
}

export const AT = '2026-12-30T12:00:00';
export const nothing = () => improveState({ state: 'nothing', at: AT, cost_usd: 0.21 });
export const waiting = (verdict: ImproveBrief['verdict'] = 'PASS') =>
  improveState({
    state: 'waiting',
    offered: brief(3, verdict),
    at: AT,
    cost_usd: 0.21,
    summary: '- shortened the description',
  });
export const kept = () => ({ ...waiting(), state: 'kept' as const });
