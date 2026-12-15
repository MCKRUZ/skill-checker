import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { SkillDetail, UsageSummary } from '../../core/models';
import { InventorySkill } from '../../core/skill-inventory-models';
import { tokenText } from '../servers/server-words';
import { SwitchPanel } from '../skill/switch-panel';
import { UsagePanel } from '../skill/usage-panel';
import { VerdictBadge } from '../../shared/verdict-badge';
import { onLine, placeOf, sourceLine } from './skill-words';

/** The right pane of the Skills page: one skill, what it is, where it loads, its switch, runs and last check. */
@Component({
  selector: 'sc-inventory-detail',
  imports: [DatePipe, RouterLink, SwitchPanel, UsagePanel, VerdictBadge],
  templateUrl: './inventory-detail.html',
  styleUrl: './inventory-detail.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class InventoryDetail {
  readonly skill = input.required<InventorySkill>();
  /** Its board copy in full, for the on/off switch; null while it loads or when it has none. */
  readonly board = input<SkillDetail | null>(null);
  readonly projects = input(0);
  readonly usageSummary = input<UsageSummary | null>(null);
  readonly busy = input(false);
  readonly importAll = output<void>();
  readonly uninstall = output<InventorySkill>();

  protected readonly place = computed(() => placeOf(this.skill()));
  protected readonly on = computed(() => onLine(this.skill(), this.projects()));
  protected readonly source = computed(() => sourceLine(this.skill()));
  protected readonly cost = computed(() => tokenText(this.skill().tokens));
  protected readonly pluginName = computed(() => this.skill().plugin.split('@')[0]);
}
