import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { TokenState } from '../../core/token-models';
import { UsagePage } from './usage-page';
import { overview, projectRows, sessionDetail, sessionPage, state } from './usage-words.spec';

class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  private handler: (e: EngineEvent) => void = () => undefined;
  constructor(private readonly tokenState: TokenState = state()) {}
  on(handler: (e: EngineEvent) => void): () => void {
    this.handler = handler;
    return () => undefined;
  }
  emit(event: string, data: Record<string, unknown>): void {
    this.handler({ event, data } as EngineEvent);
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    const replies: Record<string, unknown> = {
      'tokens.state': this.tokenState,
      'tokens.badge': {
        read: !!this.tokenState.last_scan,
        cost: 12.5,
        tokens: 1_000_000,
        unpriced: 0,
      },
      'tokens.scan': { id: 'job_1', kind: 'token-scan', status: 'running' },
      'tokens.overview': overview({ days: (params['days'] as 30) ?? 30 }),
      'tokens.sessions': sessionPage(),
      'tokens.session':
        params['session'] === 's1'
          ? sessionDetail({ session: 's1', title: 'Fix the build', skills: [] })
          : sessionDetail(),
      'tokens.projects': projectRows(),
    };
    return Promise.resolve((replies[method] ?? null) as T);
  }
  made(method: string): Record<string, unknown>[] {
    return this.calls.filter((c) => c.method === method).map((c) => c.params);
  }
}

async function setup(engine = new FakeEngine()) {
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: engine }],
  });
  const fixture = TestBed.createComponent(UsagePage);
  const settle = async () => {
    for (let i = 0; i < 4; i++) {
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  await settle();
  const el = () => fixture.nativeElement as HTMLElement;
  const button = (text: string) =>
    [...el().querySelectorAll<HTMLButtonElement>('button')].find((b) =>
      b.textContent!.trim().startsWith(text),
    )!;
  const click = async (text: string) => {
    button(text).click();
    await settle();
  };
  return { engine, el, button, click, settle };
}

describe('the Usage page', () => {
  it('should ask before the first read of the logs, and say how big it is', async () => {
    const { engine, el, click } = await setup(new FakeEngine(state({ last_scan: '' })));
    expect(el().textContent).toContain('6,009 session logs');
    expect(el().textContent).toContain('13.9 GB');
    expect(engine.made('tokens.scan')).toEqual([]);
    await click('Read the logs');
    expect(engine.made('tokens.scan').length).toBe(1);
    expect(el().querySelector('.progress')).not.toBeNull();
  });

  it('should show the headline figures, a column for every day and the models', async () => {
    const { el, engine, click } = await setup();
    const tiles = [...el().querySelectorAll('.tile .value')].map((t) => t.textContent!.trim());
    expect(tiles).toEqual(['$12.50', '1M', '3', '25%']);
    expect(el().querySelectorAll('sc-columns-chart')[0].querySelectorAll('.slot').length).toBe(30);
    const models = [...el().querySelectorAll('.models .label')].map((m) => m.textContent!.trim());
    expect(models).toEqual(['Opus 5.5', 'Haiku 4.5']);
    await click('Tokens');
    expect(el().querySelector('.plot')!.getAttribute('aria-label')).toContain(
      'Tokens for each day',
    );
    await click('7 days');
    expect(engine.made('tokens.overview').at(-1)).toEqual({ days: 7 });
  });

  it('should read a column with the arrow keys', async () => {
    const { el, settle } = await setup();
    const plot = el().querySelector<HTMLElement>('.plot')!;
    plot.dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }));
    await settle();
    expect(el().querySelector('.tip')!.textContent).toContain('$0');
  });

  it('should list sessions newest first and show what one used', async () => {
    const { el, engine, click } = await setup();
    await click('Sessions');
    const names = [...el().querySelectorAll('.row .name')].map((n) => n.textContent!.trim());
    expect(names).toEqual(['Session s2-abcde', 'Fix the build']);
    expect(el().querySelector('.detail')!.textContent).toContain('tdd');
    await click('Fix the build');
    expect(engine.made('tokens.session').at(-1)).toEqual({ session: 's1' });
    expect(el().querySelector('.detail h2')!.textContent!.trim()).toBe('Fix the build');
    expect(el().querySelector('.detail')!.textContent).toContain('No skill ran in this session.');
  });

  it("should open a project's sessions from the comparison, and let the filter go", async () => {
    const { el, engine, click } = await setup();
    await click('Projects');
    const names = [...el().querySelectorAll('.projects .name')].map((n) => n.textContent!.trim());
    expect(names).toEqual(['alpha', 'No project folder']);
    await click('2 sessions');
    expect(engine.made('tokens.sessions').at(-1)).toEqual({
      days: 30,
      project: 'C:/work/alpha',
      query: '',
      offset: 0,
    });
    expect(el().querySelector('.filter')).not.toBeNull();
    el().querySelector<HTMLButtonElement>('.filter .clear')!.click();
    await click('Sessions');
    expect(engine.made('tokens.sessions').at(-1)).toEqual({
      days: 30,
      project: null,
      query: '',
      offset: 0,
    });
  });

  it('should reload when a read of the logs finishes', async () => {
    const { engine, settle } = await setup();
    const before = engine.made('tokens.overview').length;
    engine.emit('job.finished', { subject: 'tokens', kind: 'token-scan', status: 'done' });
    await settle();
    expect(engine.made('tokens.overview').length).toBeGreaterThan(before);
    expect(engine.made('tokens.state').length).toBeGreaterThan(1);
  });
});
