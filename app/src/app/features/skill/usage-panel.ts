import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { DatePipe } from '@angular/common';
import { SkillUsage, UsageSummary } from '../../core/models';
import { AgoPipe } from '../../shared/format';
import { folderName } from '../../shared/origin-tags';

/** How often a skill ran, how recently, how it was started and in which projects. */
@Component({
  selector: 'sc-usage-panel',
  imports: [AgoPipe, DatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let s = summary();
    @if (usage(); as u) {
      <p>
        Used <b>{{ u.uses }}</b> {{ u.uses === 1 ? 'time' : 'times' }}: {{ u.uses_30d }} in the last 30
        days, {{ u.uses_90d }} in 90. Last used {{ u.last_used | ago }}.
        <span class="faint">
          Claude chose it {{ u.by_claude }}×; typed as a command {{ u.by_command }}×.
        </span>
      </p>
      <div class="places">
        @for (p of places(); track p.project) {
          <span class="tag" [title]="p.project">{{ p.label }} · {{ p.uses }}</span>
        }
      </div>
    } @else if (s?.last_scan) {
      <p class="faint">
        No runs found in Claude Code's logs on this computer{{
          s?.first_run ? ' since ' + (s?.first_run | date: 'd MMM y') : ''
        }}.
      </p>
    } @else {
      <p class="faint">Usage appears once Claude Code's logs have been read.</p>
    }
  `,
  styles: `
    p {
      margin: 0;
      font-size: 13px;
    }
    .places {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      margin-top: 6px;
    }
    .tag {
      font-size: 12px;
      line-height: 1.5;
      padding: 0 6px;
      border-radius: var(--radius-sm);
      background: var(--hover);
      color: var(--ink-2);
    }
  `,
})
export class UsagePanel {
  readonly usage = input<SkillUsage | null | undefined>(null);
  readonly summary = input<UsageSummary | null>(null);
  protected readonly places = computed(() =>
    (this.usage()?.projects ?? []).map((p) => ({
      ...p,
      label: p.project ? folderName(p.project) : 'Folder not recorded',
    })),
  );
}
