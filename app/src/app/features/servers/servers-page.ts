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
import { NgTemplateOutlet } from '@angular/common';
import { InfoTip } from '../../shared/info-tip';
import { Engine } from '../../core/engine';
import { EngineEvent, JobView } from '../../core/models';
import { Notifier } from '../../core/notifier';
import {
  ServerChange,
  ServerTest,
  ServerTestConfirm,
  ServersList,
} from '../../core/server-models';
import { ProjectDetail } from './project-detail';
import { costText, projectEntries, projectRows } from './project-view';
import { RunConfirmDialog } from './run-confirm-dialog';
import { ServerAsk, ServerDetail, TestAsk } from './server-detail';
import {
  STATUS_HEADINGS,
  ServerGroup,
  ServerStatus,
  groupCost,
  groupNotes,
  groupServers,
  needsYou,
  runsIn,
  statusOf,
} from './server-groups';
import {
  AttentionItem,
  aboutLine,
  batchSummary,
  problems,
  reviewCount,
  nameParts,
  sortServers,
  testWords,
  tokenText,
} from './server-words';
import { SwitchDialog } from './switch-dialog';

/** What a finished switch or undo job carries. */
type FinishedJob = Pick<JobView, 'id' | 'title' | 'status' | 'error'> & {
  readonly subject?: string;
  readonly result?: unknown;
};

type JobKind = 'switch' | 'undo' | 'probe';

const MOVES: Readonly<Record<string, number>> = { ArrowUp: -1, ArrowDown: 1 };

/** One row per server, the same rows under status headings, or one row per project. */
type View = 'server' | 'status' | 'project';

const STATUS_ORDER = new Map(STATUS_HEADINGS.map((h, i) => [h.status, i]));

/**
 * Every MCP server Claude Code can start: what needs attention, one row per server (all its copies together),
 * and everything about the chosen copy on the right, with switches per project or everywhere (preview first,
 * then Undo).
 */
@Component({
  selector: 'sc-servers-page',
  imports: [NgTemplateOutlet, InfoTip, ProjectDetail, ServerDetail, SwitchDialog, RunConfirmDialog],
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
  private readonly runConfirm = viewChild.required(RunConfirmDialog);

  protected readonly list = signal<ServersList | null>(null);
  protected readonly text = signal('');
  /** The chosen row: a server name. */
  protected readonly chosen = signal('');
  /** The chosen copy of that server, by key. */
  protected readonly chosenCopy = signal('');
  /** The last switch that went through, for the Undo bar. */
  protected readonly lastSwitch = signal<{ text: string; changeId: string } | null>(null);
  /** Switches and undos started here and not finished yet, by job id. */
  private readonly running = signal<ReadonlyMap<string, { kind: JobKind; key: string }>>(new Map());
  /** A switch or undo is running; connection tests don't hold switching back. */
  protected readonly busy = computed(() =>
    [...this.running().values()].some((j) => j.kind !== 'probe'),
  );
  /** Keys of servers whose test was asked for and the engine hasn't answered yet. */
  private readonly asking = signal<ReadonlySet<string>>(new Set());
  /** Keys of servers whose connection test is running, or about to. */
  protected readonly testing = computed(
    () =>
      new Set([
        ...this.asking(),
        ...[...this.running().values()].filter((j) => j.kind === 'probe').map((j) => j.key),
      ]),
  );
  protected readonly view = signal<View>('server');
  /** The chosen row in the project view: a project path. */
  protected readonly chosenProject = signal('');
  /** Jobs that finished before their start call replied, so the reply can still be settled. */
  private recent = new Map<string, FinishedJob>();

  protected readonly nameParts = nameParts;

  protected readonly names = computed(
    () => new Map((this.list()?.projects ?? []).map((p) => [p.path, p.name])),
  );
  protected readonly everywhere = computed(() => this.list()?.everywhere ?? 'everywhere');
  private readonly groups = computed(() => groupServers(this.list()?.servers ?? []));
  /** Server rows in the order shown: by status heading first in the By status view. */
  protected readonly shown = computed(() => {
    const q = this.text().trim().toLowerCase();
    const found = q ? this.groups().filter((g) => g.name.toLowerCase().includes(q)) : this.groups();
    if (this.view() !== 'status') return found;
    const at = (g: ServerGroup) => STATUS_ORDER.get(statusOf(g)) ?? 0;
    return [...found].sort((a, b) => at(a) - at(b));
  });
  /** What each row says, worked out once per list rather than on every check. */
  protected readonly rows = computed(() =>
    this.shown().map((g) => ({
      group: g,
      runs: runsIn(g, this.names()),
      needs: needsYou(g, this.names()),
      notes: groupNotes(g),
      cost: groupCost(g),
      status: statusOf(g),
      // The copy the row opens on; another copy may run a different program, so its words aren't borrowed.
      about: aboutLine(g.copies[0].about),
    })),
  );
  /** The server rows as table sections: one untitled section, or one per status heading that has servers. */
  protected readonly sections = computed(() => {
    const rows = this.rows();
    if (this.view() !== 'status') {
      return rows.length ? [{ status: 'all' as ServerStatus | 'all', title: '', text: '', rows }] : [];
    }
    return STATUS_HEADINGS.map((h) => ({ ...h, rows: rows.filter((r) => r.status === h.status) })).filter(
      (sec) => sec.rows.length,
    );
  });
  protected readonly selected = computed(
    () => this.shown().find((g) => g.name === this.chosen()) ?? this.shown()[0] ?? null,
  );
  /** The copy shown on the right; the row's first copy when the chosen one is gone (switched away, say). */
  protected readonly selectedCopy = computed(() => {
    const g = this.selected();
    return g ? (g.copies.find((c) => c.key === this.chosenCopy()) ?? g.copies[0]) : null;
  });
  protected readonly attention = computed(() => problems(sortServers(this.list()?.servers ?? [])));
  protected readonly reviews = computed(() => reviewCount(this.list()?.servers ?? []));
  protected readonly totals = computed(() => {
    const all = this.groups();
    const on = all.filter((g) => g.copies.some((c) => Object.values(c.states).includes('on')));
    return { all: all.length, projects: this.list()?.projects.length ?? 0, on: on.length };
  });

  private readonly projects = computed(() =>
    projectRows(this.groups(), this.list()?.servers ?? [], this.list()?.projects ?? [], this.names()),
  );
  protected readonly shownProjects = computed(() => {
    const q = this.text().trim().toLowerCase();
    const rows = q
      ? this.projects().filter((p) => p.name.toLowerCase().includes(q))
      : this.projects();
    return rows.map((p) => ({ ...p, costText: costText(p.cost) }));
  });
  protected readonly selectedProject = computed(
    () =>
      this.shownProjects().find((p) => p.path === this.chosenProject()) ??
      this.shownProjects()[0] ??
      null,
  );
  protected readonly projectServers = computed(() => {
    const p = this.selectedProject();
    return p ? projectEntries(this.groups(), p.path) : [];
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
      this.notify.error('Could not list your MCP servers', e);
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

  /** A connection test of any copy on this row is running. */
  protected rowTesting(g: ServerGroup): boolean {
    const t = this.testing();
    return g.copies.some((c) => t.has(c.key));
  }

  protected choose(name: string): void {
    this.chosen.set(name);
  }

  protected chooseProject(path: string): void {
    this.chosenProject.set(path);
  }

  /** Switch views; a search for servers is kept, but project names are another kind of name, so it starts empty. */
  protected setView(view: View): void {
    if (view === this.view()) return;
    if ((view === 'project') !== (this.view() === 'project')) this.text.set('');
    this.view.set(view);
  }

  /** The row ids of the view on show, in order, and the selected one. */
  private rowIds(): { ids: string[]; at: string | undefined } {
    return this.view() !== 'project'
      ? { ids: this.shown().map((g) => g.name), at: this.selected()?.name }
      : { ids: this.shownProjects().map((p) => p.path), at: this.selectedProject()?.path };
  }

  /** An attention item: show its server's row, clearing a search that hides it. */
  protected goTo(item: AttentionItem): void {
    if (this.view() === 'project') this.view.set('server');
    if (!this.shown().some((g) => g.name === item.name)) this.text.set('');
    this.chosen.set(item.name);
    this.chosenCopy.set(item.key);
    afterNextRender(() => this.focusRow(), { injector: this.injector });
  }

  /** Up, down, Home and End move the selection and the focus together. */
  protected step(event: KeyboardEvent): void {
    const { ids: list, at: current } = this.rowIds();
    const at = list.indexOf(current ?? '');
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
    if (this.view() !== 'project') this.chosen.set(list[target]);
    else this.chosenProject.set(list[target]);
    this.focusRow();
  }

  /** Focus the selected row's button, e.g. when the button that opened the dialog is gone. */
  protected focusRow(): void {
    const { at } = this.rowIds();
    if (at === undefined) return;
    const attr = this.view() !== 'project' ? 'data-server' : 'data-project';
    const row = this.host.nativeElement.querySelector<HTMLElement>(`[${attr}="${CSS.escape(at)}"]`);
    row?.focus();
    row?.scrollIntoView({ block: 'nearest' });
  }

  protected ask(a: ServerAsk): void {
    if (this.busy()) return;
    // Pin the selection, so a re-sort after the switch keeps this copy in the detail pane.
    this.chosen.set(a.server.name);
    this.chosenCopy.set(a.server.key);
    this.dialog().open(a);
  }

  /** A switch the dialog started, an undo or a test: settle it now if it already ended, else wait for its event. */
  protected track(job: JobView, kind: JobKind = 'switch'): void {
    if (kind !== 'probe') this.lastSwitch.set(null);
    const early = this.recent.get(job.id);
    this.running.update((r) => new Map([...r, [job.id, { kind, key: job.subject }]]));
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

  /** Test a server's connection; a project's unapproved server asks first. */
  protected async test(a: TestAsk, confirmed = false): Promise<void> {
    const key = a.server.key;
    if (this.testing().has(key)) return;
    this.asking.update((k) => new Set([...k, key]));
    try {
      const params = confirmed ? { key, confirmed } : { key };
      const reply = await this.engine.call<JobView | ServerTestConfirm>('servers.test', params);
      if ('needs_confirm' in reply) this.runConfirm().open(a, reply);
      else this.track(reply, 'probe');
    } catch (e) {
      this.notify.error(`Could not test ${a.server.name}`, e);
    } finally {
      this.asking.update((k) => new Set([...k].filter((x) => x !== key)));
    }
  }

  private settle(id: string, job: FinishedJob): void {
    const run = this.running().get(id);
    this.running.update((r) => new Map([...r].filter(([x]) => x !== id)));
    this.recent.delete(id);
    if (job.status !== 'done') {
      this.notify.error(`${job.title} did not finish`, job.error || job.status);
    } else if (run?.kind === 'probe') {
      this.tested(run.key, job.result as ServerTest | null);
    } else {
      this.switched(job.title, run?.kind === 'switch' ? job.result : null);
    }
  }

  private tested(key: string, result: ServerTest | null): void {
    const name = this.list()?.servers.find((s) => s.key === key)?.name ?? key;
    if (!result) this.notify.good(`Tested ${name}`);
    else if (result.status === 'ok') {
      this.notify.good(
        `${name} works`,
        `${result.tools.length} ${result.tools.length === 1 ? 'tool' : 'tools'}, ${tokenText(result.loaded)} at start`,
      );
    } else this.notify.error(`${name}: ${testWords[result.status]}`, result.error);
  }

  private switched(title: string, result: unknown): void {
    const changes = (result as { changes?: readonly ServerChange[] } | null)?.changes ?? [];
    const [batch] = batchSummary(changes, this.names());
    this.notify.good(title, batch?.text ?? '');
    if (batch) {
      this.lastSwitch.set({ text: `${changes[0].name}: ${batch.text}`, changeId: batch.changeId });
    }
  }
}
