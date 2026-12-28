import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { describe, expect, it } from 'vitest';
import { claudeModels } from '../../shared/claude-models.testing';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { GradingEstimate, SetupView } from '../../core/setup-models';
import { filterText } from '../../shared/filters/filters.testing';
import { setupItem } from '../overview/overview-words.spec';
import { SetupPage } from './setup-page';

const FLOOT = {
  kind: 'connector_off',
  name: 'claude.ai Floot',
  label: 'Turn off in Claude Code',
} as const;
const PLUGIN = { kind: 'plugin_off', id: 'caveman@m', label: 'Turn off everywhere' } as const;

function page(grading: GradingEstimate | null): SetupView {
  return {
    groups: [
      { id: 'done', title: 'Did the job get done' },
      { id: 'unused', title: 'Parts that don’t earn their place' },
      { id: 'skills', title: 'Skills' },
    ],
    items: [
      setupItem({
        id: 'done',
        group: 'done',
        title: 'Did the job get done',
        state: 'warn',
        grading,
        value: '7 of 10 graded sessions got the job done',
      }),
      setupItem({
        id: 'unused_connectors',
        group: 'unused',
        title: 'claude.ai connectors',
        state: 'warn',
        rows: [{ name: 'claude.ai Floot', last_used: '', fix: FLOOT }],
      }),
      setupItem({
        id: 'unused_plugins',
        group: 'unused',
        title: 'Plugins',
        state: 'warn',
        rows: [{ name: 'caveman@m', last_used: '', fix: PLUGIN }],
      }),
      setupItem({
        id: 'missing_tools',
        group: 'skills',
        title: 'Skills that name tools you don’t have',
        state: 'warn',
        rows: [
          {
            name: 'deep-research-plus',
            tools: ['Bifrost', 'mcp__sequential-thinking__sequentialthinking'],
            why: 'A tool you no longer have',
            board_id: 'b_1',
          },
          {
            name: 'old-helper',
            tools: ['mcp__gitnexus__query'],
            why: 'A tool gone',
            board_id: null,
          },
        ],
      }),
    ],
    switched_off: [{ id: 'week', title: 'This week' }],
  };
}

class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  private handlers: ((e: EngineEvent) => void)[] = [];
  constructor(private readonly grading: GradingEstimate | null) {}
  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers = [...this.handlers, handler];
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }
  private finish(id: string, result: unknown): void {
    setTimeout(() =>
      this.handlers.forEach((h) =>
        h({ event: 'job.finished', data: { id, status: 'done', error: '', result } }),
      ),
    );
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    const fix = params['fix'] as { kind?: string } | undefined;
    const replies: Record<string, unknown> = {
      'setup.view': page(this.grading),
      'setup.preview': {
        allowed: true,
        steps: ['Add claude.ai Floot to deniedMcpServers'],
        notes: [],
      },
      'setup.fix':
        fix?.kind === 'plugin_off'
          ? { job: { id: 'job_p', status: 'running' } }
          : { undo: { route: 'switch.undo', change_id: 'sw_1' } },
      'switch.undo': { id: 'job_u', status: 'running' },
      'grading.run': { id: 'job_g', status: 'running' },
      'claude.models': claudeModels(),
    };
    if (method === 'setup.fix' && fix?.kind === 'plugin_off') this.finish('job_p', {});
    if (method === 'switch.undo') this.finish('job_u', {});
    if (method === 'grading.run')
      this.finish('job_g', { graded: 3, spent_usd: 0.21, stopped_at_limit: false });
    return Promise.resolve((replies[method] ?? null) as T);
  }
}

async function setup(grading: GradingEstimate | null) {
  const engine = new FakeEngine(grading);
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: engine }],
  });
  const fixture = TestBed.createComponent(SetupPage);
  const settle = async () => {
    for (let i = 0; i < 5; i++) {
      await fixture.whenStable();
      await new Promise((r) => setTimeout(r));
      fixture.detectChanges();
    }
  };
  await settle();
  const el = fixture.nativeElement as HTMLElement;
  const text = () => el.textContent!.replace(/\s+/g, ' ');
  const button = (label: string) =>
    [...el.querySelectorAll('button')].find((b) => b.textContent!.trim().startsWith(label))!;
  return { engine, el, text, button, settle };
}

const ON: GradingEstimate = {
  enabled: true,
  limit_usd: 1,
  ungraded: 30,
  each_usd: 0.07,
  per_run: 13,
};

describe('the Your setup page', () => {
  it('should list each skill that names a missing tool, linked to its page when it has one', async () => {
    const { el } = await setup(null);
    const rows = [...el.querySelectorAll('[data-id="missing_tools"] tbody tr')];
    expect(rows.map((r) => r.textContent!.replace(/\s+/g, ' ').trim())).toEqual([
      'deep-research-plus Bifrost; mcp__sequential-thinking__sequentialthinking A tool you no longer have',
      'old-helper mcp__gitnexus__query A tool gone',
    ]);
    expect(rows[0].querySelector('a')!.getAttribute('href')).toBe('/skills/b_1');
    expect(rows[1].querySelector('a')).toBeNull();
  });

  it('should filter one item’s rows and leave the others alone', async () => {
    const { el, settle } = await setup(null);
    const item = (id: string) => el.querySelector<HTMLElement>(`[data-id="${id}"]`)!;
    await filterText(item('missing_tools'), 'tools', 'gitnexus', settle);
    const names = [...item('missing_tools').querySelectorAll('tbody tr td:first-child')];
    expect(names.map((n) => n.textContent!.trim())).toEqual(['old-helper']);
    expect(item('unused_plugins').querySelectorAll('tbody tr').length).toBe(1);
  });

  it('should show each item’s state and say what is switched off in Settings', async () => {
    const { text, el } = await setup(null);
    expect(text()).toContain('7 of 10 graded sessions got the job done');
    expect(el.querySelector('[data-id="done"] .state')!.textContent).toContain('Worth a look');
    expect(text()).toContain('Switched off in Settings: This week.');
  });

  it('should never offer to grade while grading is off', async () => {
    const { text, engine, el } = await setup({ ...ON, enabled: false });
    expect(text()).toContain('Paid grading is off');
    expect([...el.querySelectorAll('button')].some((b) => b.textContent!.includes('Grade'))).toBe(
      false,
    );
    expect(engine.calls.some((c) => c.method === 'grading.run')).toBe(false);
  });

  it('should say what grading sends and costs before it runs, and grade only on the second press', async () => {
    const { button, engine, settle, text } = await setup(ON);
    button('Grade sessions').click();
    await settle();
    expect(engine.calls.some((c) => c.method === 'grading.run')).toBe(false);
    expect(text()).toContain('never tool output');
    expect(text()).toContain('spends at most $1.00');
    // 30 sessions at about $0.07 each with Opus is past the $1.00 limit, so the limit is what it costs.
    expect(text()).toContain('about $1.00');
    button('Grade, up to $1.00').click();
    await settle();
    expect(engine.calls.filter((c) => c.method === 'grading.run').map((c) => c.params)).toEqual([
      { model: 'claude-opus-5-5' },
    ]);
  });

  it('should preview a fix, make it only on confirm, then offer Undo', async () => {
    const { button, engine, settle, text } = await setup(null);
    button('Turn off in Claude Code').click();
    await settle();
    expect(engine.calls.some((c) => c.method === 'setup.fix')).toBe(false);
    expect(text()).toContain('Add claude.ai Floot to deniedMcpServers');
    const confirms = [
      ...document.querySelectorAll('.confirm button.primary'),
    ] as HTMLButtonElement[];
    confirms[0].click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'setup.fix')!.params['fix']).toEqual(FLOOT);
    expect(text()).toContain('Done: Turn off in Claude Code: claude.ai Floot.');
    button('Undo').click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'switch.undo')!.params).toEqual({
      change_id: 'sw_1',
    });
  });

  it('should point a plugin fix, which runs as a job, to the Plugins page to put it back', async () => {
    const { button, settle, text, el } = await setup(null);
    button('Turn off everywhere').click();
    await settle();
    (el.querySelector('.confirm button.primary') as HTMLButtonElement).click();
    await settle();
    expect(text()).toContain('Turn it back on from the Plugins page.');
    expect([...el.querySelectorAll('button')].some((b) => b.textContent!.trim() === 'Undo')).toBe(
      false,
    );
  });
});
