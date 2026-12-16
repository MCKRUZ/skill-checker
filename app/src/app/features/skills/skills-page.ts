import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { Engine } from '../../core/engine';
import { SkillDetail } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { InventorySkill, SkillInventory } from '../../core/skill-inventory-models';
import { SkillsStore } from '../../core/skills.store';
import { InfoTip } from '../../shared/info-tip';
import { VerdictBadge } from '../../shared/verdict-badge';
import { tokenText } from '../servers/server-words';
import { InventoryDetail } from './inventory-detail';
import {
  DEFAULT_SORT,
  SkillSort,
  SkillSortKey,
  isOff,
  loadsEverywhere,
  nextSort,
  matchesSearch,
  offSomewhere,
  onLine,
  runsText,
  sections,
} from './skill-words';

const MOVES: Readonly<Record<string, number>> = { ArrowUp: -1, ArrowDown: 1 };

/** Every skill Claude Code loads on this computer now: where it comes from, where it's on, its check and runs. */
@Component({
  selector: 'sc-skills-page',
  imports: [InfoTip, InventoryDetail, NgTemplateOutlet, VerdictBadge],
  templateUrl: './skills-page.html',
  styleUrl: './skills-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class SkillsPage {
  private readonly engine = inject(Engine);
  protected readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);

  protected readonly list = signal<SkillInventory | null>(null);
  protected readonly text = signal('');
  private readonly chosen = signal<string | null>(null);
  /** The selected skill's board copy in full, for its on/off switch. */
  protected readonly board = signal<SkillDetail | null>(null);
  protected readonly busy = signal(false);
  /** The column the rows are sorted by, inside each band; a click on a column name changes it. */
  protected readonly sort = signal<SkillSort>(DEFAULT_SORT);

  protected readonly onLine = onLine;
  protected readonly runsText = runsText;
  protected readonly isOff = isOff;
  protected readonly tokenText = tokenText;

  protected readonly shown = computed(() =>
    (this.list()?.skills ?? []).filter((s) => matchesSearch(s, this.text())),
  );
  protected readonly sections = computed(() => sections(this.shown(), this.sort()));
  /** The rows in the order shown, for the arrow keys. */
  private readonly order = computed(() =>
    this.sections().flatMap((sec) => sec.groups.flatMap((g) => g.skills)),
  );
  protected readonly selected = computed<InventorySkill | null>(() => {
    const rows = this.order();
    return rows.find((s) => s.ref === this.chosen()) ?? rows[0] ?? null;
  });
  protected readonly totals = computed(() => {
    const all = this.list()?.skills ?? [];
    return {
      all: all.length,
      off: all.filter(offSomewhere).length,
      everywhere: tokenText(all.filter(loadsEverywhere).reduce((n, s) => n + s.tokens, 0)),
      missing: all.filter((s) => !s.board_id).length,
    };
  });

  constructor() {
    effect(() => {
      this.store.changed();
      void this.load();
    });
    effect(() => {
      const id = this.selected()?.board_id ?? null;
      void this.loadBoard(id);
    });
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<SkillInventory>('skills.inventory'));
    } catch (e) {
      this.notify.error('Could not read the skills Claude Code loads', e);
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

  protected sortBy(key: SkillSortKey): void {
    this.sort.update((current) => nextSort(current, key));
  }

  protected ariaSort(key: SkillSortKey): 'ascending' | 'descending' | 'none' {
    const { key: on, dir } = this.sort();
    if (on !== key) return 'none';
    return dir === 'asc' ? 'ascending' : 'descending';
  }

  protected choose(ref: string): void {
    this.chosen.set(ref);
  }

  /** Up, down, Home and End move the selection and the focus together. */
  protected step(event: KeyboardEvent): void {
    const refs = this.order().map((s) => s.ref);
    const at = refs.indexOf(this.selected()?.ref ?? '');
    const target =
      event.key === 'Home'
        ? 0
        : event.key === 'End'
          ? refs.length - 1
          : MOVES[event.key] !== undefined
            ? Math.min(refs.length - 1, Math.max(0, at + MOVES[event.key]))
            : -1;
    if (target < 0 || !refs[target]) return;
    event.preventDefault();
    this.chosen.set(refs[target]);
    const row = this.host.nativeElement.querySelector<HTMLElement>(
      `[data-ref="${CSS.escape(refs[target])}"]`,
    );
    row?.focus();
    row?.scrollIntoView({ block: 'nearest' });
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
        `Uninstall ${s.name}? Its folder is moved to a backup and any folder it replaced is put back.`,
      )
    )
      return;
    try {
      await this.engine.call('installs.uninstall', { install_id: s.install.id });
      this.notify.info(`Uninstalled ${s.name}`, 'The installed copy was moved to a backup.');
      await this.load();
    } catch (e) {
      this.notify.error('Uninstall failed', e);
    }
  }
}
