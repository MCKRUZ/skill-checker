import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { EngineEvent, JobView } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { Server, ServerChange, ServersList } from '../../core/server-models';
import { ServerDetail, ServerAsk } from './server-detail';
import {
  AttentionItem,
  batchSummary,
  problems,
  reachLine,
  reviewCount,
  scopeLabel,
  sortServers,
} from './server-words';
import { SwitchDialog } from './switch-dialog';

/** What a finished switch or undo job carries. */
type FinishedJob = Pick<JobView, 'id' | 'title' | 'status' | 'error'> & {
  readonly result?: { readonly changes?: readonly ServerChange[] } | null;
};

type JobKind = 'switch' | 'undo';

const MOVES: Readonly<Record<string, number>> = { ArrowUp: -1, ArrowDown: 1 };

/**
 * Every tool (MCP) server Claude Code can start: what needs attention, a table of servers, and everything about the
 * chosen one on the right, with switches per project or everywhere (preview first, then Undo).
 */
@Component({
  selector: 'sc-servers-page',
  imports: [ServerDetail, SwitchDialog],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './servers-page.html',
  styleUrl: './servers-page.scss',
})
export class ServersPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly injector = inject(Injector);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly dialog = viewChild.required(SwitchDialog);

  protected readonly list = signal<ServersList | null>(null);
  protected readonly text = signal('');
  protected readonly chosen = signal('');
  /** The last switch that went through, for the Undo bar. */
  protected readonly lastSwitch = signal<{ text: string; changeId: string } | null>(null);
  /** Switches and undos started here and not finished yet, by job id. */
  private readonly running = signal<ReadonlyMap<string, JobKind>>(new Map());
  protected readonly busy = computed(() => this.running().size > 0);
  /** Jobs that finished before their start call replied, so the reply can still be settled. */
  private recent = new Map<string, FinishedJob>();

  protected readonly reach = reachLine;
  protected readonly scopeLabel = scopeLabel;

  protected readonly names = computed(
    () => new Map((this.list()?.projects ?? []).map((p) => [p.path, p.name])),
  );
  protected readonly everywhere = computed(() => this.list()?.everywhere ?? 'everywhere');
  private readonly sorted = computed(() => sortServers(this.list()?.servers ?? []));
  protected readonly shown = computed(() => {
    const q = this.text().trim().toLowerCase();
    return q ? this.sorted().filter((s) => s.name.toLowerCase().includes(q)) : this.sorted();
  });
  protected readonly selected = computed(
    () => this.shown().find((s) => s.key === this.chosen()) ?? this.shown()[0] ?? null,
  );
  protected readonly attention = computed(() => problems(this.sorted(), this.names()));
  protected readonly reviews = computed(() => reviewCount(this.sorted()));
  protected readonly totals = computed(() => {
    const all = this.list()?.servers ?? [];
    const on = all.filter((s) => Object.values(s.states).includes('on')).length;
    return { all: all.length, projects: this.list()?.projects.length ?? 0, on };
  });

  constructor() {
    const off = this.engine.on((e) => this.onEvent(e));
    inject(DestroyRef).onDestroy(off);
    void this.load();
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<ServersList>('servers.list'));
    } catch (e) {
      this.notify.error('Could not list your tool servers', e);
    }
  }

  private onEvent(e: EngineEvent): void {
    if (e.event === 'servers.changed') {
      void this.load();
    } else if (e.event === 'job.finished') {
      const job = e.data as unknown as FinishedJob;
      const id = String(e.data['job'] ?? job.id ?? '');
      if (this.running().has(id)) this.settle(id, job);
      else this.recent = new Map([...this.recent, [id, job] as const].slice(-20));
    }
  }

  protected noteCount(s: Server): string {
    const problem = s.notes.filter((n) => n.level === 'problem').length;
    const review = s.notes.length - problem;
    return [
      problem ? `${problem} ${problem === 1 ? 'problem' : 'problems'}` : '',
      review ? `${review} to review` : '',
    ]
      .filter(Boolean)
      .join(', ');
  }

  protected hasProblem(s: Server): boolean {
    return s.notes.some((n) => n.level === 'problem');
  }

  protected waiting(s: Server): boolean {
    return Object.values(s.states).includes('pending');
  }

  protected choose(key: string): void {
    this.chosen.set(key);
  }

  /** An attention item: show its server's row, clearing a search that hides it. */
  protected goTo(item: AttentionItem): void {
    if (!this.shown().some((s) => s.key === item.key)) this.text.set('');
    this.chosen.set(item.key);
    afterNextRender(() => this.focusRow(), { injector: this.injector });
  }

  /** Up, down, Home and End move the selection and the focus together. */
  protected step(event: KeyboardEvent): void {
    const list = this.shown();
    const at = list.findIndex((s) => s.key === this.selected()?.key);
    const target =
      event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? list.length - 1
          : MOVES[event.key] !== undefined
            ? Math.min(list.length - 1, Math.max(0, at + MOVES[event.key]))
            : -1;
    if (target < 0 || !list[target]) return;
    event.preventDefault();
    this.chosen.set(list[target].key);
    this.focusRow();
  }

  /** Focus the selected row's button, e.g. when the button that opened the dialog is gone. */
  protected focusRow(): void {
    const key = this.selected()?.key;
    if (!key) return;
    const row = this.host.nativeElement.querySelector<HTMLElement>(
      `[data-key="${CSS.escape(key)}"]`,
    );
    row?.focus();
    row?.scrollIntoView({ block: 'nearest' });
  }

  protected ask(a: ServerAsk): void {
    if (this.busy()) return;
    // Pin the selection, so a re-sort after the switch keeps this server in the detail pane.
    this.chosen.set(a.server.key);
    this.dialog().open(a);
  }

  /** A switch the dialog started, or an undo: settle it now if it already ended, else wait for its event. */
  protected track(job: JobView, kind: JobKind = 'switch'): void {
    this.lastSwitch.set(null);
    const early = this.recent.get(job.id);
    this.running.update((r) => new Map([...r, [job.id, kind]]));
    if (job.status !== 'running') this.settle(job.id, job as FinishedJob);
    else if (early) this.settle(job.id, early);
  }

  protected async undo(changeId: string): Promise<void> {
    if (this.busy()) return;
    this.lastSwitch.set(null);
    try {
      const job = await this.engine.call<JobView>('switch.undo', { change_id: changeId });
      this.track(job, 'undo');
    } catch (e) {
      this.notify.error('Undo did not start', e);
    }
  }

  private settle(id: string, job: FinishedJob): void {
    const kind = this.running().get(id);
    this.running.update((r) => new Map([...r].filter(([x]) => x !== id)));
    this.recent.delete(id);
    if (job.status !== 'done') {
      this.notify.error(`${job.title} did not finish`, job.error || job.status);
      return;
    }
    const changes = kind === 'switch' ? (job.result?.changes ?? []) : [];
    const [batch] = batchSummary(changes, this.names());
    this.notify.good(job.title, batch?.text ?? '');
    if (batch) {
      this.lastSwitch.set({ text: `${changes[0].name}: ${batch.text}`, changeId: batch.changeId });
    }
  }
}
