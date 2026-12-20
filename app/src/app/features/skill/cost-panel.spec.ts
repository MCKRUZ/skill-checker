import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { ToolRun } from '../../core/models';
import { CostPanel, costs } from './cost-panel';

function run(metrics: Record<string, unknown>, over: Partial<ToolRun> = {}): ToolRun {
  return {
    tool: 'builtin-efficiency',
    display: 'skillcheck efficiency',
    kind: 'efficiency',
    status: 'ok',
    metrics,
    ...over,
  } as unknown as ToolRun;
}

const METRICS = { tokens_every_chat: 117, tokens_each_use: 1717, tokens_if_all_read: 15899 };

describe('what a skill costs', () => {
  it('should read the three costs from the efficiency checker', () => {
    expect(costs([run({}, { tool: 'cisco' }), run(METRICS)])).toEqual({
      everyChat: 117,
      eachUse: 1717,
      allRead: 15899,
    });
  });

  it('should say nothing for a report made before the checker existed, or when it failed', () => {
    expect(costs([])).toBeNull();
    expect(costs([run({ tokens_every_chat: 'x' })])).toBeNull();
    expect(costs([run(METRICS, { status: 'error' })])).toBeNull();
  });

  function text(metrics: Record<string, unknown>): string {
    const f = TestBed.createComponent(CostPanel);
    f.componentRef.setInput('runs', [run(metrics)]);
    f.detectChanges();
    return (f.nativeElement as HTMLElement).textContent!.replace(/\s+/g, ' ');
  }

  it('should show each cost beside when it is paid', () => {
    const shown = text(METRICS);
    expect(shown).toContain('~117 tokensIn every chat');
    expect(shown).toContain('~1,717 tokensEach time it is used');
    expect(shown).toContain('~15,899 tokensIf it reads every file');
  });

  it('should explain a zero, and leave out the files when there are none', () => {
    const shown = text({ tokens_every_chat: 0, tokens_each_use: 50, tokens_if_all_read: 50 });
    expect(shown).toContain('not in the list Claude sees');
    expect(shown).not.toContain('every file');
  });
});
