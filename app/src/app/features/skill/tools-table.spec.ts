import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { ToolRun } from '../../core/models';
import { ToolsTable } from './tools-table';

function run(tool: string, status: ToolRun['status'], reason = ''): ToolRun {
  return {
    tool,
    display: tool.toUpperCase(),
    kind: 'live',
    status,
    reason,
    duration_s: 0,
    findings: [],
    score: null,
    verdict: '',
    metrics: {},
    links: {},
    counts: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
    flagged: false,
  };
}

function render(runs: ToolRun[], startable: string[]) {
  const fixture = TestBed.createComponent(ToolsTable);
  fixture.componentRef.setInput('runs', runs);
  fixture.componentRef.setInput('startable', startable);
  fixture.detectChanges();
  const started: string[] = [];
  fixture.componentInstance.start.subscribe((id: string) => started.push(id));
  const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
  return { buttons, started };
}

describe('ToolsTable', () => {
  it('should offer Run… only on a skipped checker that waits to be started by hand', () => {
    const { buttons } = render(
      [
        run('skillevaluator-t3', 'skipped', 'runs only when you start it'),
        run('skillscan-test', 'ok'),
        run('cisco', 'skipped', 'Not installed'),
      ],
      ['skillevaluator-t3', 'skillscan-test'],
    );
    expect(buttons.map((b) => b.textContent?.trim())).toEqual(['Run…']);
  });

  it('should ask the page to start that checker when Run… is clicked', () => {
    const { buttons, started } = render(
      [run('skillevaluator-t3', 'skipped', 'runs only when you start it')],
      ['skillevaluator-t3'],
    );
    buttons[0].click();
    expect(started).toEqual(['skillevaluator-t3']);
  });

  it('should show no button when nothing is startable', () => {
    const { buttons } = render([run('skillevaluator-t3', 'skipped', 'x')], []);
    expect(buttons).toHaveLength(0);
  });
});
