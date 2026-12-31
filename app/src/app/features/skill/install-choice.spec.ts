import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { Install, InstallPreview, SkillDetail } from '../../core/models';
import { improveState } from '../../shared/improve-state.testing';
import { SkillPage } from './skill-page';

const TARGET = 'C:\\Users\\u\\.claude\\skills\\tidy';
const CHECK = { id: 'c1', status: 'done', verdict: 'PASS' };
const OURS = {
  id: 'in1',
  version_id: 'v1',
  target_path: TARGET,
  backup_path: '',
  installed_at: '2026-12-21T09:00:00',
  removed_at: null,
} as Install;
const DETAIL = {
  id: 'sk1',
  name: 'tidy',
  origin: {},
  stage: 'installed',
  improve: improveState(),
  versions: [
    { id: 'v2', number: 2, created_by: 'claude-improve', checks: [CHECK] },
    { id: 'v1', number: 1, created_by: 'import', checks: [CHECK] },
  ],
  installs: [OURS],
  makes: [],
  pipelines: [],
  changes: [],
  switch_changes: [],
  same_name: [],
} as unknown as SkillDetail;
const PLAN: InstallPreview = {
  version_id: 'v2',
  name: 'tidy',
  target_path: TARGET,
  verdict: 'PASS',
  allowed: 'yes',
  reason: '',
  exists: true,
  replaces_install: OURS,
  replaces_other: false,
  changes: { added: [], removed: [], changed: ['SKILL.md'] },
};

/** Stands in for the engine: replies come back at once and every call is recorded. */
class FakeEngine {
  constructor(
    private readonly detail: SkillDetail,
    private readonly plan: InstallPreview,
  ) {}
  calls: [string, Record<string, unknown>][] = [];
  on(): () => void {
    return () => undefined;
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls = [...this.calls, [method, params]];
    if (method === 'skills.get') return Promise.resolve(this.detail as T);
    if (method === 'skills.list') return Promise.resolve([] as T);
    if (method === 'installs.preview') return Promise.resolve(this.plan as T);
    if (method === 'installs.apply') return Promise.resolve({ ...OURS, leftover: '' } as T);
    if (method === 'checks.report') return Promise.reject(new Error('no report in this test'));
    if (method === 'claude.models') return Promise.resolve({ features: [], models: [] } as T);
    return Promise.resolve([] as T);
  }
}

class Rig {
  constructor(
    private readonly fixture: ComponentFixture<SkillPage>,
    readonly engine: FakeEngine,
  ) {}
  private get el(): HTMLElement {
    return this.fixture.nativeElement as HTMLElement;
  }
  async settle(): Promise<void> {
    await this.fixture.whenStable();
    this.fixture.detectChanges();
  }
  text(selector: string): string {
    return (this.el.querySelector(selector)?.textContent ?? '').replace(/\s+/g, ' ').trim();
  }
  buttons(within = ''): string[] {
    return [...this.el.querySelectorAll(`${within} button`)].map((b) => b.textContent!.trim());
  }
  async click(label: string, within = ''): Promise<void> {
    const found = [...this.el.querySelectorAll<HTMLElement>(`${within} button, ${within} label`)];
    const hit = found.find((e) => e.textContent!.replace(/\s+/g, ' ').trim().startsWith(label));
    if (!hit)
      throw new Error(`No "${label}" among: ${found.map((e) => e.textContent).join(' | ')}`);
    (hit.querySelector('input') ?? hit).click();
    await this.settle();
  }
  applied(): Record<string, unknown>[] {
    return this.engine.calls.filter(([m]) => m === 'installs.apply').map(([, p]) => p);
  }
}

async function open(detail = DETAIL, plan = PLAN): Promise<Rig> {
  const engine = new FakeEngine(detail, plan);
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: engine }],
  });
  const fixture = TestBed.createComponent(SkillPage);
  fixture.componentRef.setInput('id', 'sk1');
  const rig = new Rig(fixture, engine);
  await rig.settle();
  await rig.settle();
  return rig;
}

describe('installing over an installed skill', () => {
  it('should still offer Install when skillcheck already installed the skill', async () => {
    const page = await open();
    expect(page.buttons()).toEqual(expect.arrayContaining(['Install…', 'Uninstall']));
  });

  it('should say which version is installed', async () => {
    expect((await open()).text('.installed-note')).toContain('v1 is installed at');
  });

  it('should archive the installed copy unless told otherwise', async () => {
    const page = await open();
    await page.click('Install…');
    await page.click('Archive and install', '.panel');
    expect(page.applied()).toEqual([{ version_id: 'v2', override: false, existing: 'archive' }]);
  });

  it('should install over the copy when that is picked, and say it is deleted', async () => {
    const page = await open();
    await page.click('Install…');
    await page.click('Install over it', '.existing');
    expect(page.text('.existing')).toContain('deleted for good');
    await page.click('Install over it', '.row');
    expect(page.applied()).toEqual([{ version_id: 'v2', override: false, existing: 'replace' }]);
  });

  it('should only promise something back on uninstall when something was archived', async () => {
    const nothing = await open();
    await nothing.click('Install…');
    expect(nothing.text('.existing')).toContain('Uninstalling then leaves nothing in its place');
    TestBed.resetTestingModule();

    const earlier = { ...PLAN, replaces_install: { ...OURS, backup_path: 'C:\\b\\tidy' } };
    const something = await open(DETAIL, earlier);
    await something.click('Install…');
    expect(something.text('.existing')).toContain('puts back what was archived before it');
  });

  it('should ask nothing when no copy is there', async () => {
    const page = await open(
      { ...DETAIL, installs: [] },
      { ...PLAN, exists: false, replaces_install: null, changes: null },
    );
    await page.click('Install…');
    expect(page.text('.existing')).toBe('');
    await page.click('Install', '.panel');
    expect(page.applied()).toHaveLength(1);
  });
});
