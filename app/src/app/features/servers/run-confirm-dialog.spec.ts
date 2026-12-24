import { ComponentFixture, TestBed } from '@angular/core/testing';
import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import { Server } from '../../core/server-models';
import { RunConfirmDialog } from './run-confirm-dialog';
import { TestAsk } from './server-detail';

const SERVER = { key: 'project:db', name: 'db' } as Server;
const CONFIRM = {
  needs_confirm: true as const,
  runs: 'npx db-mcp --token ***',
  reason: 'Not approved yet.',
};

function setup(): ComponentFixture<RunConfirmDialog> {
  const fixture = TestBed.createComponent(RunConfirmDialog);
  document.body.appendChild(fixture.nativeElement);
  return fixture;
}

function opener(): HTMLButtonElement {
  const b = document.createElement('button');
  b.textContent = 'Test connection';
  document.body.appendChild(b);
  b.focus();
  return b;
}

function button(fixture: ComponentFixture<RunConfirmDialog>, text: string): HTMLButtonElement {
  const all = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')];
  const found = all.find((b) => b.textContent?.trim() === text);
  if (!found) throw new Error(`no ${text} button`);
  return found;
}

describe('RunConfirmDialog', () => {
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

  it('should show what would run and focus Cancel, not Run it', async () => {
    const fixture = setup();
    fixture.componentInstance.open({ server: SERVER, opener: opener(), model: 'claude-haiku-5-5' }, CONFIRM);
    await fixture.whenStable();

    expect(fixture.nativeElement.querySelector('.runs').textContent).toBe(CONFIRM.runs);
    expect(fixture.nativeElement.textContent).toContain(CONFIRM.reason);
    expect(document.activeElement).toBe(button(fixture, 'Cancel'));
  });

  it('should pass the confirmed test on and give focus back to its opener', async () => {
    const fixture = setup();
    const asked: TestAsk[] = [];
    fixture.componentInstance.confirmed.subscribe((a) => asked.push(a));
    const from = opener();
    fixture.componentInstance.open({ server: SERVER, opener: from, model: 'claude-haiku-5-5' }, CONFIRM);
    await fixture.whenStable();

    button(fixture, 'Run it').click();

    expect(asked.map((a) => a.server.key)).toEqual([SERVER.key]);
    expect(document.activeElement).toBe(from);
  });

  it('should start nothing on Cancel', async () => {
    const fixture = setup();
    let asked = 0;
    fixture.componentInstance.confirmed.subscribe(() => asked++);
    fixture.componentInstance.open({ server: SERVER, opener: opener(), model: 'claude-haiku-5-5' }, CONFIRM);
    await fixture.whenStable();

    button(fixture, 'Cancel').click();

    expect(asked).toBe(0);
  });
});
