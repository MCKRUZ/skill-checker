import { ComponentFixture, TestBed } from '@angular/core/testing';
import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { Server, ServerPreview } from '../../core/server-models';
import { SwitchDialog } from './switch-dialog';

const A = 'C:\\code\\alpha';

const SERVER: Server = {
  key: 'user:files',
  name: 'files',
  scope: 'user',
  plugin: null,
  project: null,
  source: 'C:\\Users\\me\\.claude.json',
  transport: 'stdio',
  command: 'npx',
  args: [],
  url: '',
  env_names: [],
  header_names: [],
  always_load: false,
  left: false,
  states: { [A]: 'on' },
  notes: [],
  changes: [],
  test: null,
  about: [],
};

function preview(scope: string, allowed = true): ServerPreview {
  return {
    key: SERVER.key,
    action: 'off',
    scope,
    allowed,
    reason: allowed ? '' : `Refused for ${scope}`,
    steps: [],
    notes: [],
    projects: [{ project: A, name: 'alpha', before: 'on', after: 'off' }],
  };
}

/** Preview replies the test releases by hand, in any order. */
class FakeEngine {
  readonly waiting: { params: { scope: string }; resolve: (p: ServerPreview) => void }[] = [];

  call<T>(method: string, params: { scope: string }): Promise<T> {
    if (method !== 'servers.preview') return Promise.reject(new Error(`unexpected ${method}`));
    return new Promise<T>((resolve) =>
      this.waiting.push({ params, resolve: (p) => resolve(p as T) }),
    );
  }

  on(): () => void {
    return () => undefined;
  }
}

function setup(): { fixture: ComponentFixture<SwitchDialog>; engine: FakeEngine } {
  const engine = new FakeEngine();
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(SwitchDialog);
  fixture.componentRef.setInput('projects', [{ path: A, name: 'alpha' }]);
  fixture.componentRef.setInput('everywhere', 'everywhere');
  document.body.appendChild(fixture.nativeElement);
  return { fixture, engine };
}

function opener(): HTMLButtonElement {
  const b = document.createElement('button');
  b.textContent = 'Turn off…';
  document.body.appendChild(b);
  b.focus();
  return b;
}

function button(fixture: ComponentFixture<SwitchDialog>, text: string): HTMLButtonElement {
  const all = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
  const found = all.find((b) => b.textContent?.trim() === text);
  if (!found) throw new Error(`no ${text} button`);
  return found;
}

/** Lets a released engine reply run through its awaits, then renders. */
async function settle(fixture: ComponentFixture<SwitchDialog>): Promise<void> {
  await new Promise((r) => setTimeout(r));
  await fixture.whenStable();
}

describe('SwitchDialog', () => {
  beforeAll(() => {
    // jsdom has no modal dialogs; these behave like the browser's for what the dialog relies on.
    HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function (this: HTMLDialogElement) {
      if (!this.open) return;
      this.open = false;
      this.dispatchEvent(new Event('close'));
    };
  });

  afterEach(() => {
    document.body.innerHTML = '';
  });

  it('should focus Cancel when it opens, so Enter never confirms by accident', async () => {
    const { fixture } = setup();
    const from = opener();
    fixture.componentInstance.open({
      server: SERVER,
      action: 'off',
      scope: 'everywhere',
      opener: from,
    });
    await fixture.whenStable();

    expect(document.activeElement).toBe(button(fixture, 'Cancel'));
  });

  it('should give focus back to the button that opened it', async () => {
    const { fixture } = setup();
    const from = opener();
    fixture.componentInstance.open({
      server: SERVER,
      action: 'off',
      scope: 'everywhere',
      opener: from,
    });
    await fixture.whenStable();

    button(fixture, 'Cancel').click();
    await fixture.whenStable();

    expect(document.activeElement).toBe(from);
  });

  it('should hand focus to the page when the opener is gone', async () => {
    const { fixture } = setup();
    let lost = 0;
    fixture.componentInstance.lostFocus.subscribe(() => lost++);
    const from = opener();
    fixture.componentInstance.open({
      server: SERVER,
      action: 'off',
      scope: 'everywhere',
      opener: from,
    });
    await fixture.whenStable();

    from.remove();
    button(fixture, 'Cancel').click();

    expect(lost).toBe(1);
  });

  it('should keep Confirm off until an allowed preview arrives, ignoring stale replies', async () => {
    const { fixture, engine } = setup();
    fixture.componentInstance.open({
      server: SERVER,
      action: 'off',
      scope: 'everywhere',
      opener: opener(),
    });
    await fixture.whenStable();
    expect(button(fixture, 'Turn off').disabled).toBe(true);

    const select = (fixture.nativeElement as HTMLElement).querySelector('select')!;
    select.value = A;
    select.dispatchEvent(new Event('change'));
    // The reply for the first choice lands after the second was asked for: it must not show.
    engine.waiting[0].resolve(preview('everywhere'));
    await settle(fixture);
    expect(button(fixture, 'Turn off').disabled).toBe(true);

    engine.waiting[1].resolve(preview(A, false));
    await settle(fixture);
    expect(fixture.nativeElement.textContent).toContain(`Refused for ${A}`);
    expect(button(fixture, 'Turn off').disabled).toBe(true);
  });

  it('should allow Confirm once the preview for the current choice is allowed', async () => {
    const { fixture, engine } = setup();
    fixture.componentInstance.open({ server: SERVER, action: 'off', scope: A, opener: opener() });
    engine.waiting[0].resolve(preview(A));
    await settle(fixture);

    expect(fixture.nativeElement.textContent).toContain('alpha');
    expect(button(fixture, 'Turn off').disabled).toBe(false);
  });
});
