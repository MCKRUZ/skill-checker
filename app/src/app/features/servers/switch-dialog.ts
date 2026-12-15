import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  input,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { JobView } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { Server, ServerAction, ServerPreview, ServerProject } from '../../core/server-models';
import { ServerAsk } from './server-detail';
import { projectName, stateWords } from './server-words';

interface Snapshot {
  readonly server: Server;
  readonly action: ServerAction;
  readonly scope: string;
}

const VERB: Readonly<Record<ServerAction, string>> = {
  on: 'Turn on',
  off: 'Turn off',
  approve: 'Approve',
  reject: 'Reject',
};

/**
 * The preview before any switch: what would change in which project, and the exact file edits. Nothing is written
 * until Confirm; Cancel is focused first so Enter never confirms by accident.
 */
@Component({
  selector: 'sc-switch-dialog',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './switch-dialog.html',
  styleUrl: './switch-dialog.scss',
})
export class SwitchDialog {
  readonly projects = input.required<readonly ServerProject[]>();
  readonly everywhere = input.required<string>();
  /** The switch job started by Confirm. */
  readonly started = output<JobView>();
  /** The dialog closed and the button that opened it is gone; the page decides where focus goes. */
  readonly lostFocus = output<void>();

  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly injector = inject(Injector);
  private readonly dialog = viewChild.required<ElementRef<HTMLDialogElement>>('dialog');
  private readonly cancelButton = viewChild.required<ElementRef<HTMLButtonElement>>('cancel');

  protected readonly snap = signal<Snapshot | null>(null);
  protected readonly preview = signal<ServerPreview | null>(null);
  protected readonly failed = signal('');
  protected readonly applying = signal(false);
  protected readonly words = stateWords;
  private opener: HTMLElement | null = null;
  /** Counts preview requests, so a slow reply for an earlier choice is dropped. */
  private request = 0;

  private readonly names = computed(() => new Map(this.projects().map((p) => [p.path, p.name])));
  protected readonly title = computed(() => {
    const s = this.snap();
    return s ? `${VERB[s.action]} ${s.server.name}?` : '';
  });
  protected readonly verb = computed(() => VERB[this.snap()?.action ?? 'off']);
  protected readonly danger = computed(() => this.snap()?.action === 'reject');
  /** Where the action can apply: every project, or one where it would change something. */
  protected readonly scopes = computed(() => {
    const s = this.snap();
    if (!s) return [];
    const one = (path: string) => ({ value: path, label: projectName(path, this.names()) });
    if (s.action === 'approve' || s.action === 'reject')
      return s.server.project ? [one(s.server.project)] : [];
    const from = s.action === 'off' ? 'on' : 'off';
    const paths = Object.entries(s.server.states)
      .filter(([path, state]) => state === from || path === s.scope)
      .map(([path]) => one(path))
      .sort((a, b) => a.label.localeCompare(b.label));
    return s.server.project ? paths : [{ value: this.everywhere(), label: 'Everywhere' }, ...paths];
  });
  protected readonly canConfirm = computed(() => !!this.preview()?.allowed && !this.applying());

  open(ask: ServerAsk): void {
    this.opener = ask.opener ?? (document.activeElement as HTMLElement | null);
    this.snap.set({ server: ask.server, action: ask.action, scope: ask.scope });
    const dialog = this.dialog().nativeElement;
    if (!dialog.open) dialog.showModal();
    afterNextRender(
      () => {
        if (dialog.open) this.cancelButton().nativeElement.focus();
      },
      { injector: this.injector },
    );
    void this.load();
  }

  protected choose(scope: string): void {
    this.snap.update((s) => (s ? { ...s, scope } : s));
    void this.load();
  }

  private async load(): Promise<void> {
    const s = this.snap();
    if (!s) return;
    const n = ++this.request;
    this.preview.set(null);
    this.failed.set('');
    try {
      const params = { key: s.server.key, action: s.action, scope: s.scope };
      const p = await this.engine.call<ServerPreview>('servers.preview', params);
      if (n === this.request) this.preview.set(p);
    } catch (e) {
      if (n === this.request) this.failed.set(e instanceof Error ? e.message : String(e));
    }
  }

  protected async confirm(): Promise<void> {
    const s = this.snap();
    if (!s || !this.canConfirm()) return;
    this.applying.set(true);
    try {
      const params = { key: s.server.key, action: s.action, scope: s.scope };
      this.started.emit(await this.engine.call<JobView>('servers.apply', params));
      this.close();
    } catch (e) {
      this.notify.error('That did not start', e);
    } finally {
      this.applying.set(false);
    }
  }

  protected close(): void {
    this.dialog().nativeElement.close();
  }

  /** Esc, Cancel and Confirm all end here: forget the switch and put focus back where it was. */
  protected closed(): void {
    const opener = this.opener;
    this.opener = null;
    this.request++;
    this.snap.set(null);
    this.preview.set(null);
    this.failed.set('');
    if (opener?.isConnected) opener.focus();
    else this.lostFocus.emit();
  }
}
