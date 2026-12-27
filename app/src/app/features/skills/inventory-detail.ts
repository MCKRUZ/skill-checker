import { ChangeDetectionStrategy, Component, computed, input, output, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { SkillDetail, UsageSummary } from '../../core/models';
import { InventorySkill } from '../../core/skill-inventory-models';
import { tokenText } from '../servers/server-words';
import { SwitchPanel } from '../skill/switch-panel';
import { UsagePanel } from '../skill/usage-panel';
import { VerdictBadge } from '../../shared/verdict-badge';
import { MadeByPanel } from './made-by-panel';
import { PackRemovePanel } from './pack-remove-panel';
import { SetSwitchPanel } from './set-switch-panel';
import { listedText, onLine, placeOf, sourceLine } from './skill-words';

/** The right pane of the Skills page: one skill, what it is, where it loads, its switch, runs and last check. */
@Component({
  selector: 'sc-inventory-detail',
  imports: [
    DatePipe,
    MadeByPanel,
    PackRemovePanel,
    RouterLink,
    SetSwitchPanel,
    SwitchPanel,
    UsagePanel,
    VerdictBadge,
  ],
  templateUrl: './inventory-detail.html',
  styleUrl: './inventory-detail.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class InventoryDetail {
  readonly skill = input.required<InventorySkill>();
  /** Its board copy in full, for its switch; null while it loads or when it has none. */
  readonly board = input<SkillDetail | null>(null);
  readonly projects = input(0);
  readonly usageSummary = input<UsageSummary | null>(null);
  readonly busy = input(false);
  readonly importAll = output<void>();
  readonly uninstall = output<InventorySkill>();
  /** Skills of a pack were removed, or who made a skill was set by hand, so the page should read the skills again. */
  readonly packChanged = output<void>();
  /** The skill whose pack-removal panel is open; it closes when another skill is shown. */
  protected readonly removing = signal<string | null>(null);

  protected readonly place = computed(() => placeOf(this.skill()));
  protected readonly on = computed(() => onLine(this.skill(), this.projects()));
  protected readonly source = computed(() => sourceLine(this.skill()));
  protected readonly cost = computed(() => tokenText(this.skill().tokens));
  protected readonly seen = computed(() => listedText(this.skill()));
  protected readonly pluginName = computed(() => this.skill().plugin.split('@')[0]);
  protected readonly isPack = computed(() => this.skill().via === 'pack' && !!this.skill().repo);
  protected readonly panelOpen = computed(() => this.removing() === this.skill().ref);
}
