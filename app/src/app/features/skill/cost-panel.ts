import { DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { ToolRun } from '../../core/models';

export interface Costs {
  readonly everyChat: number;
  readonly eachUse: number;
  readonly allRead: number;
}

/** The three costs the efficiency checker measured, or null when it didn't run. */
export function costs(runs: readonly ToolRun[]): Costs | null {
  const m = runs.find((r) => r.tool === 'builtin-efficiency' && r.status === 'ok')?.metrics;
  const [everyChat, eachUse, allRead] = [
    m?.['tokens_every_chat'],
    m?.['tokens_each_use'],
    m?.['tokens_if_all_read'],
  ];
  return typeof everyChat === 'number' && typeof eachUse === 'number' && typeof allRead === 'number'
    ? { everyChat, eachUse, allRead }
    : null;
}

/** What the skill costs in tokens, and when each cost is paid. */
@Component({
  selector: 'sc-cost-panel',
  imports: [DecimalPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (costs(); as c) {
      <section class="card">
        <h2>What it costs to run</h2>
        <p class="sub">
          Estimates. Ways to save are under All findings, from “skillcheck efficiency”. They never
          change the verdict.
        </p>
        <div class="costs">
          <div>
            <b>~{{ c.everyChat | number }} tokens</b>
            <span>In every chat</span>
            <small>
              {{
                c.everyChat
                  ? 'Its name and description, used or not.'
                  : 'It is not in the list Claude sees.'
              }}
            </small>
          </div>
          <div>
            <b>~{{ c.eachUse | number }} tokens</b>
            <span>Each time it is used</span>
            <small>The instructions, which then stay in the chat.</small>
          </div>
          @if (c.allRead > c.eachUse) {
            <div>
              <b>~{{ c.allRead | number }} tokens</b>
              <span>If it reads every file</span>
              <small>The most it can load. Usually it reads only some.</small>
            </div>
          }
        </div>
      </section>
    }
  `,
  styles: `
    .sub {
      color: var(--ink-2);
      font-size: 12.5px;
      margin: 3px 0 12px;
    }

    .costs {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
      gap: 14px;
    }

    .costs div {
      display: flex;
      flex-direction: column;
      gap: 2px;
    }

    b {
      font-size: 18px;
      font-variant-numeric: tabular-nums;
    }

    small {
      color: var(--ink-3);
      font-size: 12px;
    }
  `,
})
export class CostPanel {
  readonly runs = input.required<readonly ToolRun[]>();
  protected readonly costs = computed(() => costs(this.runs()));
}
