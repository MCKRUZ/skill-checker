import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  signal,
  untracked,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { EngineEvent, JobView } from '../../core/models';
import { Notifier } from '../../core/notifier';
import {
  ProfileApplied,
  ProfileItemView,
  ProfileKind,
  ProfileList,
  ProfilePreview,
  ProfileSummary,
  ProfileView,
} from '../../core/profile-models';
import { DataGrid } from '../../shared/data-grid/data-grid';
import { GridCell } from '../../shared/data-grid/grid-templates';
import { AgoPipe } from '../../shared/format';
import {
  EVERYWHERE,
  KINDS,
  KIND_WORDS,
  PROFILE_SORT,
  SHOWN,
  changeText,
  count,
  countsText,
  differsText,
  inNameOrder,
  itemState,
  nameProblem,
  placeText,
  profileColumns,
  sections,
} from './profile-words';
import { selectedKey } from '../../shared/data-grid/grid-model';

/** The last apply, for the Undo bar. */
interface Done {
  readonly text: string;
  readonly batch: string;
}

/**
 * The Profiles page: named sets of switches (skills, plugins, MCP servers on or off) for everywhere or one project.
 * A new one is saved from what is on now; its switches can be flipped or dropped, then saved. Applying shows what
 * would change first, then changes only that, as one job; one Undo puts all of it back.
 */
@Component({
  selector: 'sc-profiles-page',
  imports: [AgoPipe, DataGrid, GridCell],
  templateUrl: './profiles-page.html',
  styleUrls: ['../parts/parts-page.scss', './profiles-page.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ProfilesPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);

  protected readonly list = signal<ProfileList | null>(null);
  private readonly chosen = signal<string | null>(null);
  protected readonly view = signal<ProfileView | null>(null);
  protected readonly draft = signal<readonly ProfileItemView[] | null>(null);
  protected readonly filter = signal('');
  protected readonly showAll = signal<ReadonlySet<ProfileKind>>(new Set());
  protected readonly review = signal<ProfilePreview | null>(null);
  protected readonly renaming = signal<string | null>(null);
  protected readonly busy = signal(false);
  protected readonly applying = signal('');
  protected readonly done = signal<Done | null>(null);
  protected readonly error = signal('');

  protected readonly newName = signal('');
  protected readonly newScope = signal(EVERYWHERE);
  protected readonly newKinds = signal<ReadonlySet<ProfileKind>>(new Set(KINDS));
  protected readonly newError = signal('');

  protected readonly KINDS = KINDS;
  protected readonly KIND_WORDS = KIND_WORDS;
  protected readonly SHOWN = SHOWN;
  protected readonly EVERYWHERE = EVERYWHERE;
  protected readonly countsText = countsText;
  protected readonly placeText = placeText;
  protected readonly itemState = itemState;
  protected readonly changeText = changeText;
  protected readonly count = count;
  protected readonly idOf = (p: ProfileSummary) => p.id;
  protected readonly columns = profileColumns();
  protected readonly defaultSort = PROFILE_SORT;

  /** The profiles' ids in the order the table shows them, so the first can be opened. */
  protected readonly order = signal<readonly string[]>([]);
  protected readonly rows = computed(() => inNameOrder(this.list()?.profiles ?? []));
  /** The chosen profile while the table shows it, or while it has unsaved changes; otherwise the first one shown. */
  protected readonly selected = computed<ProfileSummary | null>(() => {
    const hold = this.draft() !== null || this.renaming() !== null;
    const id = selectedKey(this.order(), this.chosen(), hold);
    return this.rows().find((p) => p.id === id) ?? null;
  });
  private readonly selectedId = computed(() => this.selected()?.id ?? null);
  /** The detail shown: only once it belongs to the selected profile. */
  protected readonly shown = computed(() => {
    const v = this.view();
    return v && v.id === this.selected()?.id ? v : null;
  });
  protected readonly items = computed(() => this.draft() ?? this.shown()?.items ?? []);
  protected readonly dirty = computed(() => this.draft() !== null);
  protected readonly sections = computed(() => sections(this.items(), this.filter()));
  protected readonly differs = computed(() => differsText(this.items()));
  protected readonly allowed = computed(() =>
    (this.review()?.changes ?? []).filter((c) => c.allowed),
  );

  private early = new Map<string, Record<string, unknown>>();

  constructor() {
    const off = this.engine.on((e) => this.onEvent(e));
    inject(DestroyRef).onDestroy(off);
    void this.load();
    // A pick, a sort or a filter that shows another profile first: start fresh on it and read it.
    effect(() => {
      this.selectedId();
      untracked(() => {
        this.reset();
        void this.open();
      });
    });
  }

  /** Keep the profile being changed selected, so a sort that shows another one first can't drop the change. */
  private pin(): void {
    this.chosen.set(this.selected()?.id ?? null);
  }

  protected startRename(name: string): void {
    this.pin();
    this.renaming.set(name);
  }

  protected shownItems(
    kind: ProfileKind,
    all: readonly ProfileItemView[],
  ): readonly ProfileItemView[] {
    return this.showAll().has(kind) ? all : all.slice(0, SHOWN);
  }

  protected expand(kind: ProfileKind): void {
    this.showAll.set(new Set([...this.showAll(), kind]));
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<ProfileList>('profiles.list'));
    } catch (e) {
      this.notify.error('Could not read your profiles', e);
      return;
    }
    await this.open();
  }

  private async open(): Promise<void> {
    const p = this.selected();
    if (!p) {
      this.view.set(null);
      return;
    }
    try {
      const got = await this.engine.call<ProfileView>('profiles.get', { profile_id: p.id });
      if (got.id === this.selected()?.id) this.view.set(got);
    } catch (e) {
      this.notify.error('Could not read that profile', e);
    }
  }

  protected choose(id: string): void {
    if (id === this.selected()?.id || !this.leaveDraft()) return;
    this.chosen.set(id);
  }

  private reset(): void {
    this.draft.set(null);
    this.review.set(null);
    this.renaming.set(null);
    this.filter.set('');
    this.showAll.set(new Set());
    this.error.set('');
  }

  private leaveDraft(): boolean {
    return !this.dirty() || window.confirm('Drop your unsaved changes to this profile?');
  }

  // ------------------------------------------------------------------ saving a new one
  protected toggleKind(kind: ProfileKind): void {
    const k = new Set(this.newKinds());
    if (k.has(kind)) k.delete(kind);
    else k.add(kind);
    this.newKinds.set(k);
  }

  protected async create(): Promise<void> {
    if (this.busy()) return;
    const problem =
      nameProblem(this.newName()) || (this.newKinds().size ? '' : 'Pick at least one kind.');
    if (problem) {
      this.newError.set(problem);
      return;
    }
    if (!this.leaveDraft()) return;
    this.busy.set(true);
    try {
      const got = await this.engine.call<ProfileView>('profiles.capture', {
        name: this.newName(),
        scope: this.newScope(),
        kinds: KINDS.filter((k) => this.newKinds().has(k)),
      });
      this.newName.set('');
      this.newError.set('');
      this.reset();
      this.chosen.set(got.id);
      if (got.left_out?.length) {
        this.notify.good(
          `Saved ${got.name}`,
          `Left out, as they are on in some projects and off in others: ${got.left_out.join(', ')}`,
        );
      }
    } catch (e) {
      this.newError.set(e instanceof Error ? e.message : String(e));
      return;
    } finally {
      this.busy.set(false);
    }
    await this.load();
  }

  // ------------------------------------------------------------------ editing one
  protected flip(item: ProfileItemView): void {
    this.pin();
    this.review.set(null);
    this.draft.set(
      this.items().map((i) =>
        i === item
          ? {
              ...i,
              on: !i.on,
              change: i.now !== null && i.now !== (!i.on ? 'on' : 'off'),
            }
          : i,
      ),
    );
  }

  protected drop(item: ProfileItemView): void {
    this.pin();
    this.review.set(null);
    this.draft.set(this.items().filter((i) => i !== item));
  }

  protected discard(): void {
    this.draft.set(null);
    this.error.set('');
  }

  protected async save(): Promise<void> {
    const v = this.shown();
    const d = this.draft();
    if (!v || !d || this.busy()) return;
    await this.update({
      profile_id: v.id,
      items: d.map((i) => ({ kind: i.kind, name: i.name, on: i.on })),
    });
  }

  protected async rename(): Promise<void> {
    const v = this.shown();
    const name = this.renaming();
    if (!v || name === null || this.busy()) return;
    const problem = nameProblem(name);
    if (problem) {
      this.error.set(problem);
      return;
    }
    await this.update({ profile_id: v.id, name });
  }

  private async update(params: Record<string, unknown>): Promise<void> {
    this.busy.set(true);
    try {
      this.view.set(await this.engine.call<ProfileView>('profiles.update', params));
      this.draft.set(null);
      this.renaming.set(null);
      this.error.set('');
    } catch (e) {
      this.error.set(e instanceof Error ? e.message : String(e));
      return;
    } finally {
      this.busy.set(false);
    }
    await this.load();
  }

  protected async remove(): Promise<void> {
    const v = this.shown();
    if (!v || this.busy()) return;
    const ok = window.confirm(
      `Delete the profile ${v.name}? Only skillcheck’s record of it goes; no switch changes.`,
    );
    if (!ok) return;
    try {
      await this.engine.call('profiles.delete', { profile_id: v.id });
    } catch (e) {
      this.notify.error('Could not delete the profile', e);
      return;
    }
    this.reset();
    this.chosen.set(null);
    await this.load();
  }

  // ------------------------------------------------------------------ applying
  protected async preview(): Promise<void> {
    const v = this.shown();
    if (!v || this.busy() || this.dirty()) return;
    try {
      this.review.set(
        await this.engine.call<ProfilePreview>('profiles.preview', { profile_id: v.id }),
      );
    } catch (e) {
      this.notify.error('Could not work out what would change', e);
    }
  }

  protected async apply(): Promise<void> {
    const v = this.shown();
    if (!v || this.busy() || !this.allowed().length) return;
    this.busy.set(true);
    try {
      const job = await this.engine.call<JobView>('profiles.apply', { profile_id: v.id });
      this.applying.set(job.id);
      const early = this.early.get(job.id);
      if (early) this.finished(early);
    } catch (e) {
      this.busy.set(false);
      this.notify.error('The profile did not start applying', e);
    }
  }

  private onEvent(e: EngineEvent): void {
    if (e.event !== 'job.finished') return;
    const id = String(e.data['id'] ?? '');
    if (id && id === this.applying()) this.finished(e.data);
    else if (e.data['kind'] === 'profile')
      this.early = new Map([...this.early, [id, e.data] as const].slice(-5));
  }

  private finished(data: Record<string, unknown>): void {
    this.applying.set('');
    this.busy.set(false);
    this.review.set(null);
    if (data['status'] !== 'done') {
      this.notify.error(
        `${String(data['title'] ?? 'Applying')} did not finish`,
        data['error'] || data['status'],
      );
    } else {
      const r = data['result'] as ProfileApplied;
      this.done.set({ text: r.text, batch: r.batch });
      for (const s of r.skipped) this.notify.error(`${s.label} was left as it is`, s.reason);
    }
    void this.load();
  }

  protected async undo(batch: string): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    try {
      await this.engine.call('profiles.undo', { batch });
      this.done.set(null);
      this.notify.good('Undone');
    } catch (e) {
      this.notify.error('Undo didn’t work', e);
      return;
    } finally {
      this.busy.set(false);
    }
    await this.load();
  }
}
