import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { TokenState } from '../../core/token-models';
import { judged, outcomes } from '../insights/insight-words.spec';
import { UsagePage } from './usage-page';
import { filterText, pickFilter } from '../../shared/filters/filters.testing';
import { overview, projectRows, sessionDetail, sessionList, state } from './usage-words.spec';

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
      'tokens.sessions': sessionList(),
      'tokens.session':
        params['session'] === 's1'
          ? sessionDetail({
              session: 's1',
              title: 'Fix the build',
              skills: [],
              judged: judged({
                outcome: 'not_achieved',
                friction_detail: 'The first fix broke the tests.',
                friction: { buggy_code: 2 },
              }),
            })
          : sessionDetail(),
      'tokens.projects': projectRows(),
      'insights.outcomes': outcomes(),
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

  it('should show how /insights judged a session beside its cost', async () => {
    const { el, click } = await setup();
    await click('Sessions');
    const marks = [...el().querySelectorAll('.row')].map(
      (r) => r.querySelector('.dot')?.getAttribute('aria-label') ?? '',
    );
    expect(marks).toEqual(['', '/insights: Not done']);
    expect(el().querySelector('.judged'), 'an unjudged session says nothing').toBeNull();
    await click('Fix the build');
    const judgedText = el().querySelector('.judged')!.textContent!;
    expect(judgedText).toContain('Not done');
    expect(judgedText).toContain('The first fix broke the tests.');
    expect(judgedText).toContain('Buggy code');
  });

  it('should show how the judged sessions went on Activity', async () => {
    const { el } = await setup();
    const panel = el().querySelector('sc-insight-outcomes')!;
    expect(panel.textContent).toContain('Of 50 sessions /insights judged, 45 were done');
    const labels = [...panel.querySelectorAll('.meters .label')].map((l) => l.textContent!.trim());
    expect(labels).toEqual(['Done as asked', 'Mostly done', 'Partly done', 'Not done']);
    expect(panel.querySelector('a')!.getAttribute('href')).toBe('/insights');
    const figures = [...panel.querySelectorAll('.meters li')].map((li) =>
      li.querySelectorAll('.figure')[1].textContent!.trim(),
    );
    expect(figures, 'a group with no replies on record is not shown as free').toEqual([
      '$900',
      '$300',
      '$100',
      'no cost on record',
    ]);
  });

  it('should filter every session, not only the fifty on screen', async () => {
    const [one] = sessionList().sessions;
    const many = Array.from({ length: 120 }, (_, i) => ({
      ...one,
      session: `n${i}`,
      title: `Session ${i}`,
      cost: i === 110 ? 40 : 1,
    }));
    class Busy extends FakeEngine {
      override call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
        const reply = super.call<T>(method, params);
        return method === 'tokens.sessions' ? Promise.resolve({ sessions: many } as T) : reply;
      }
    }
    const { el, engine, click, settle } = await setup(new Busy());
    await click('Sessions');
    const names = () => [...el().querySelectorAll('.row .name')].map((n) => n.textContent!.trim());
    expect(names().length).toBe(50);
    await click('Show 50 more of 70');
    expect(names().length).toBe(100);
    await pickFilter(el(), 'cost', '10 or more', settle);
    expect(names()).toEqual(['Session 110']);
    expect(engine.made('tokens.session').at(-1), 'and opens the one left').toEqual({
      session: 'n110',
    });
    await click('Clear filters');
    expect(names().length, 'a new list starts from the top').toBe(50);
    const box = el().querySelector<HTMLInputElement>('.search')!;
    box.value = 'session 119';
    box.dispatchEvent(new Event('input'));
    await settle();
    expect(names()).toEqual(['Session 119']);
  });

  it('should filter the projects and keep the totals of all of them', async () => {
    const { el, click, settle } = await setup();
    await click('Projects');
    await filterText(el(), 'project', 'work/alpha', settle);
    const names = [...el().querySelectorAll('.projects .name')].map((n) => n.textContent!.trim());
    expect(names).toEqual(['alpha']);
    expect(el().querySelector('.head')!.textContent).toContain('2 projects');
    expect(el().querySelector('.head')!.textContent).toContain('$10.00 in all');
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
    });
    expect(el().querySelector('.filter')).not.toBeNull();
    el().querySelector<HTMLButtonElement>('.filter .clear')!.click();
    await click('Sessions');
    expect(engine.made('tokens.sessions').at(-1)).toEqual({
      days: 30,
      project: null,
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
