import { TestBed } from '@angular/core/testing';
import { Engine } from '../../core/engine';
import { ImproveState } from '../../core/models';
import { claudeModels } from '../../shared/claude-models.testing';
import { brief, improveState, kept, nothing, waiting } from '../../shared/improve-state.testing';
import { DecisionStrip } from './decision-strip';

class FakeEngine {
  readonly calls: [string, unknown][] = [];
  on(): () => void {
    return () => undefined;
  }
  call<T>(method: string, params?: unknown): Promise<T> {
    this.calls.push([method, params]);
    const diff = { base_number: 1, version_number: 3, files: [], summary: {} };
    return Promise.resolve((method === 'versions.diff' ? diff : claudeModels()) as T);
  }
}

async function setup(state: ImproveState, busy = false) {
  const engine = new FakeEngine();
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(DecisionStrip);
  fixture.componentRef.setInput('state', state);
  fixture.componentRef.setInput('busy', busy);
  const did: unknown[] = [];
  const strip = fixture.componentInstance;
  strip.improve.subscribe((e) => did.push(['improve', e.again]));
  strip.keep.subscribe(() => did.push('keep'));
  strip.reconsider.subscribe(() => did.push('reconsider'));
  strip.install.subscribe(() => did.push('install'));
  const el = fixture.nativeElement as HTMLElement;
  const settle = async () => {
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
  };
  await settle();
  const button = (text: string) =>
    [...el.querySelectorAll('button')].find((b) => b.textContent?.trim().startsWith(text));
  const press = async (text: string) => {
    button(text)!.click();
    await settle();
  };
  return { fixture, engine, el, did, button, press, settle };
}

describe('the decision strip', () => {
  it('should improve a skill with no mark at once', async () => {
    const { did, press } = await setup(improveState());
    await press('Improve');
    expect(did).toEqual([['improve', false]]);
  });

  it('should ask before improving a marked skill again, and take no for an answer', async () => {
    const { did, el, press } = await setup(nothing());
    await press('Improve again');
    expect(did).toEqual([]);
    expect(el.textContent).toContain('It cost $0.21');
    await press("Don't run it");
    expect(el.textContent).not.toContain('Run it anyway');
    expect(did).toEqual([]);
  });

  it('should improve a marked skill on a clear yes', async () => {
    const { did, press } = await setup(nothing());
    await press('Improve again');
    await press('Run it anyway');
    expect(did).toEqual([['improve', true]]);
  });

  it('should offer both versions, and compare the new one with yours', async () => {
    const { did, engine, el, press } = await setup(waiting());
    await press('What changed');
    expect(engine.calls).toContainEqual(['versions.diff', { version_id: 'v3', base_id: 'v1' }]);
    expect(el.textContent).toContain('shortened the description');
    await press('Keep v1');
    await press('Install v3');
    expect(el.textContent).not.toContain('shortened the description'); // the install panel opens where it stood
    expect(did).toEqual(['keep', 'install']);
  });

  it('should not install a blocked version, only keep yours', async () => {
    const { button } = await setup(waiting('BLOCK'));
    expect(button('Install v3')!.disabled).toBe(true);
    expect(button('Keep v1')!.disabled).toBe(false);
  });

  it('should let you reconsider only a version you turned down', async () => {
    const { did, press } = await setup(kept());
    await press('Reconsider');
    expect(did).toEqual(['reconsider']);
    TestBed.resetTestingModule();
    expect((await setup(nothing())).button('Reconsider')).toBeUndefined();
  });

  it('should decide nothing while a job works on the skill', async () => {
    const { button } = await setup(waiting(), true);
    expect(button('Keep v1')!.disabled).toBe(true);
    expect(button('Install v3')!.disabled).toBe(true);
    expect(button('What changed')!.disabled).toBe(false);
  });

  it('should close the open question when the state moves on', async () => {
    const { fixture, el, press, settle } = await setup(nothing());
    await press('Improve again');
    fixture.componentRef.setInput('state', waiting());
    await settle();
    expect(el.textContent).not.toContain('Run it anyway');
  });
});
