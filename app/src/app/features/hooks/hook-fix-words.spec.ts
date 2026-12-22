import { describe, expect, it } from 'vitest';
import {
  HookClaudeFixStatus,
  HookClaudeProposal,
  HookFixOffer,
  HookFixOption,
  HookTrial,
} from '../../core/hook-models';
import { applyConfirm, askConfirm, askLabel, costText, trialText } from './hook-fix-words';

export function timeoutFix(over: Partial<HookFixOption> = {}): HookFixOption {
  return {
    code: 'ms_timeout',
    text: 'Its timeout is 60000. Claude Code counts it in seconds, so that’s about 16 hours.',
    change: 'Set its timeout to 60 seconds.',
    ...over,
  };
}

export function ruleFix(over: Partial<HookFixOption> = {}): HookFixOption {
  return {
    code: 'matcher_rule',
    text: 'Its matcher Write(*.cs) is written like a permission rule, so the hook never runs.',
    change: 'Match Write, and run only when the rule Write(*.cs) fits.',
    also: { tool: 'Edit', rule: 'Edit(*.cs)' },
    ...over,
  };
}

/** No fixes unless given. */
export function offerOf(over: Partial<HookFixOffer> = {}): HookFixOffer {
  return {
    id: 'f#PreToolUse#0#0',
    version: 'v1',
    fixable: true,
    why_not: '',
    fixes: [],
    ...over,
  };
}

export function proposalOf(over: Partial<HookClaudeProposal> = {}): HookClaudeProposal {
  return {
    why: 'It now reads the file from its input.',
    before: '{ "matcher": "Write(*.ts)" }',
    after: '{ "matcher": "Write|Edit" }',
    script: null,
    can_try: true,
    try_note: '',
    cost_usd: 0.08,
    at: '2026-12-21T10:00:00Z',
    ...over,
  };
}

/** Claude can't be asked, and has proposed nothing, unless given. */
export function claudeOf(over: Partial<HookClaudeFixStatus> = {}): HookClaudeFixStatus {
  return {
    can_ask: false,
    why_not: 'Nothing found needs Claude.',
    price_usd: 0.1,
    proposal: null,
    refused: '',
    ...over,
  };
}

export function trialOf(over: Partial<HookTrial> = {}): HookTrial {
  return {
    exit_code: 0,
    seconds: 2,
    timed_out: false,
    changed: true,
    output: '',
    sample: 'a made-up sample.cs',
    ...over,
  };
}

describe('hook fix words', () => {
  it('should say what a trial did to the file it was handed', () => {
    expect(trialText(trialOf())).toBe(
      'It ran for 2 seconds, finished without errors, and changed a made-up sample.cs.',
    );
    expect(trialText(trialOf({ exit_code: 1, changed: false }))).toBe(
      'It ran for 2 seconds, ended with code 1, and left a made-up sample.cs as it was.',
    );
  });

  it('should leave the file out when the hook was handed none', () => {
    expect(trialText(trialOf({ sample: '' }))).toBe(
      'It ran for 2 seconds and finished without errors.',
    );
  });

  it('should say a trial that ran out of time was stopped, not that it failed', () => {
    expect(trialText(trialOf({ timed_out: true, seconds: 60, exit_code: 1 }))).toBe(
      'It was stopped after 60 seconds, its time limit.',
    );
  });

  it('should name the script in the confirm only when Claude’s fix changes it', () => {
    expect(applyConfirm()).toContain('It changes its settings file.');
    expect(applyConfirm(true)).toContain('its settings file and its script');
  });

  it('should show the usual price before asking Claude', () => {
    expect(askLabel(0.1)).toBe('Fix with Claude (about $0.10)');
    expect(askConfirm(0.1)).toContain('about $0.10');
  });

  it('should say what Claude’s fix cost only when that is known', () => {
    expect(costText(proposalOf())).toBe('Claude’s fix cost $0.080.');
    expect(costText(proposalOf({ cost_usd: null }))).toBe('');
  });
});
