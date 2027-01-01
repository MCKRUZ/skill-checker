import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  DestroyRef,
  effect,
  inject,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { SkillDetail } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { oneAtATime } from '../../core/one-at-a-time';
import { InventorySkill, SkillInventory } from '../../core/skill-inventory-models';
import { SkillsStore } from '../../core/skills.store';
import { DataGrid } from '../../shared/data-grid/data-grid';
import { GridCell, GridTip } from '../../shared/data-grid/grid-templates';
import { VerdictBadge } from '../../shared/verdict-badge';
import { tokenText } from '../servers/server-words';
import { InventoryDetail } from './inventory-detail';
import { madeSource, madeTotals, madeWord } from './made-words';
import { PackCard } from './pack-card';
import {
  SKILL_GROUPERS,
  SKILL_SORT,
  RUN_COUNTS,
  barShare,
  lastAge,
  lastText,
  listingLine,
  onState,
  checkText,
  inNameOrder,
  isOff,
  loadsEverywhere,
  matchesSearch,
  onLine,
  runsText,
  skillColumns,
  switchedText,
} from './skill-words';

/** Every skill Claude Code loads on this computer now: where it comes from, where it's on, its check and runs. */
@Component({
  selector: 'sc-skills-page',
  imports: [DataGrid, DatePipe, GridCell, GridTip, InventoryDetail, PackCard, VerdictBadge],
  templateUrl: './skills-page.html',
  styleUrl: './skills-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class SkillsPage {
  private readonly engine = inject(Engine);
  protected readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);

  protected readonly list = signal<SkillInventory | null>(null);
  protected readonly text = signal('');
  private readonly chosen = signal<string | null>(null);
  /** The selected skill's board copy in full, for its on/off switch. */
  protected readonly board = signal<SkillDetail | null>(null);
  protected readonly busy = signal(false);
  /** The lookup of who made each skill is running. */
  protected readonly checking = signal(false);
  /** GitHub's hourly limit stopped the lookup: the time it lets the lookup go on, in the user's clock. */
  protected readonly waitUntil = signal<string | null>(null);
  private asked = false;
  /** The rows' refs in the order the table shows them, so the first can be opened. */
  protected readonly order = signal<readonly string[]>([]);

  protected readonly onLine = onLine;
  protected readonly runsText = runsText;
  protected readonly checkText = checkText;
  protected readonly listingLine = listingLine;
  protected readonly tokenText = tokenText;
  protected readonly isOff = isOff;
  protected readonly onState = onState;
  protected readonly lastAge = lastAge;
  protected readonly cellLast = (s: InventorySkill) => lastText(s);
  protected readonly runIds = Object.keys(RUN_COUNTS);
  protected readonly runsOf = (s: InventorySkill, id: string) => RUN_COUNTS[id](s);
  protected readonly refOf = (s: InventorySkill) => s.ref;
  protected readonly madeWord = madeWord;
  protected readonly madeSource = madeSource;
  protected readonly made = computed(() => madeTotals(this.list()?.skills ?? []));
  protected readonly groupers = SKILL_GROUPERS;
  protected readonly defaultSort = SKILL_SORT;

  protected readonly columns = computed(() => skillColumns(this.list()?.projects ?? 0));
  /** Each run column's busiest skill, the full length of its bars. */
  private readonly mostRuns = computed(() => {
    const all = this.list()?.skills ?? [];
    return Object.fromEntries(
      Object.entries(RUN_COUNTS).map(([id, count]) => [id, Math.max(0, ...all.map(count))]),
    );
  });
  protected readonly bar = (s: InventorySkill, id: string) =>
    barShare(RUN_COUNTS[id](s), this.mostRuns()[id] ?? 0);
  protected readonly shown = computed(() =>
    inNameOrder((this.list()?.skills ?? []).filter((s) => matchesSearch(s, this.text()))),
  );
  /** The chosen skill while the table shows it; otherwise the first one shown. */
  protected readonly selected = computed<InventorySkill | null>(() => {
    const order = this.order();
    const ref = order.includes(this.chosen() ?? '') ? this.chosen() : (order[0] ?? null);
    return this.shown().find((s) => s.ref === ref) ?? null;
  });
  protected readonly totals = computed(() => {
    const all = this.list()?.skills ?? [];
    return {
      all: all.length,
      switched: switchedText(all),
      everywhere: tokenText(all.filter(loadsEverywhere).reduce((n, s) => n + s.tokens, 0)),
      missing: all.filter((s) => !s.board_id).length,
    };
  });

  private readonly load = oneAtATime(() => this.read());

  constructor() {
    const stop = this.engine.on((e) => {
      if (e.event === 'job.finished' && e.data['kind'] === 'skill-sources') {
        this.checking.set(false);
        const until = (e.data['result'] as { wait_until?: string | null } | null)?.wait_until;
        this.waitUntil.set(
          until
            ? new Date(until).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
            : null,
        );
        void this.load();
      }
    });
    inject(DestroyRef).onDestroy(stop);
    effect(() => {
      this.store.changed();
      void this.load();
    });
    effect(() => {
      const id = this.selected()?.board_id ?? null;
      void this.loadBoard(id);
    });
  }

  private async read(): Promise<void> {
    try {
      const list = await this.engine.call<SkillInventory>('skills.inventory');
      this.list.set(list);
      if (!this.asked && list.skills.some((s) => s.made.kind === 'unchecked')) {
        this.asked = true;
        void this.checkSources(false);
      }
    } catch (e) {
      this.notify.error('Could not read the skills Claude Code loads', e);
    }
  }

  /**
   * Look up who made the skills no local record explains: their names go to the public skills directory, in
   * a background job. `again` redoes earlier lookups too; labels set by hand are kept.
   */
  protected async checkSources(again: boolean): Promise<void> {
    if (this.checking()) return;
    this.checking.set(true);
    try {
      await this.engine.call('skills.check_sources', { again });
    } catch (e) {
      this.checking.set(false);
      this.notify.error('Could not check who made the skills', e);
    }
  }

  private async loadBoard(id: string | null): Promise<void> {
    if (this.board()?.id !== id) this.board.set(null);
    if (!id) return;
    try {
      const detail = await this.engine.call<SkillDetail>('skills.get', { skill_id: id });
      if (this.selected()?.board_id === id) this.board.set(detail);
    } catch (e) {
      this.notify.error('Could not read this skill’s switch', e);
    }
  }

  /** Read the skills again after a pack change; the chosen skill may be gone. */
  protected reload(): void {
    void this.load();
  }

  protected choose(ref: string): void {
    this.chosen.set(ref);
  }

  /** Bring every skill Claude Code loads onto the board, as the board's own import does. */
  protected async importAll(): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    try {
      await this.store.import('claude-code');
      this.notify.info(
        'Importing every skill Claude Code loads',
        'New ones appear on the board; your folders aren’t changed.',
      );
    } finally {
      this.busy.set(false);
    }
  }

  protected async uninstall(s: InventorySkill): Promise<void> {
    if (!s.install) return;
    if (
      !confirm(
        `Uninstall ${s.name}? Its folder is archived. If one was archived before it, that one is put back.`,
      )
    )
      return;
    try {
      await this.engine.call('installs.uninstall', { install_id: s.install.id });
      this.notify.info(`Uninstalled ${s.name}`, 'The installed copy was archived.');
      await this.load();
    } catch (e) {
      this.notify.error('Uninstall failed', e);
    }
  }
}
