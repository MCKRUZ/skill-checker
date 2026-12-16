import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { InsightReport, InsightReports } from '../../core/insight-models';
import { EngineEvent } from '../../core/models';
import { InsightsPage } from './insights-page';

const FOLDER = 'C:/Users/me/.claude/usage-data';

function report(at: string): InsightReport {
  const file = `report-${at.slice(0, 10)}-${at.slice(11).replace(/:/g, '')}.html`;
  return { file, at, path: `${FOLDER}/${file}`, bytes: 70_000 };
}

class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  constructor(private readonly reports: readonly InsightReport[]) {}
  on(_handler: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    if (method === 'insights.reports') {
      return Promise.resolve({
        folder: FOLDER,
        reports: this.reports,
      } satisfies InsightReports as T);
    }
    if (method === 'insights.report') {
      const r = this.reports.find((x) => x.file === params['file'])!;
      const html = `<html><body><h1>Report of ${r.at}</h1><script>steal()</script></body></html>`;
      return Promise.resolve({ ...r, html } as T);
    }
    return Promise.resolve(null as T);
  }
}

async function setup(reports: readonly InsightReport[]) {
  const engine = new FakeEngine(reports);
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: engine }],
  });
  const fixture = TestBed.createComponent(InsightsPage);
  const settle = async () => {
    for (let i = 0; i < 4; i++) {
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  await settle();
  const el = () => fixture.nativeElement as HTMLElement;
  return { engine, el, settle };
}

describe('the Insights page', () => {
  it('should say how to make a report when there is none, and never offer to run one', async () => {
    const { el } = await setup([]);
    expect(el().textContent).toContain('No report yet');
    expect(el().textContent).toContain('/insights');
    expect(el().querySelector('iframe')).toBeNull();
    expect([...el().querySelectorAll('button')].map((b) => b.textContent!.trim())).toEqual([]);
  });

  it('should show the newest report in a frame that can run nothing', async () => {
    const { el, engine } = await setup([
      report('2026-12-16T11:43:15'),
      report('2026-11-01T09:00:00'),
    ]);
    const frame = el().querySelector('iframe')!;
    expect(frame, 'the report frame').not.toBeNull();
    expect(frame.getAttribute('sandbox'), 'no scripts, no same-origin, no navigation').toBe('');
    expect(frame.getAttribute('srcdoc')).toContain('Report of 2026-12-16T11:43:15');
    expect(engine.calls.filter((c) => c.method === 'insights.report')[0].params['file']).toBe(
      'report-2026-12-16-114315.html',
    );
    expect(el().textContent).toContain('Dec 16, 2026 at 11:43');
    expect(el().textContent).toContain('copy buttons');
  });

  it('should switch to an earlier report when one is picked', async () => {
    const { el, settle } = await setup([
      report('2026-12-16T11:43:15'),
      report('2026-11-01T09:00:00'),
    ]);
    const select = el().querySelector('select')!;
    expect(select.options.length).toBe(2);
    select.value = select.options[1].value;
    select.dispatchEvent(new Event('change'));
    await settle();
    expect(el().querySelector('iframe')!.getAttribute('srcdoc')).toContain(
      'Report of 2026-11-01T09:00:00',
    );
  });

  it('should say when the newest report is over 30 days old', async () => {
    const { el } = await setup([report('2026-01-02T09:00:00')]);
    expect(el().textContent).toContain('Run /insights in Claude Code for a fresh one');
  });
});
