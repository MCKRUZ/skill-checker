import { DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { ToolRun } from '../../core/models';
import { verdictTone } from './verdict-tone';

const KIND_LABEL: Record<string, string> = {
  security: 'Security',
  quality: 'Quality',
  dedup: 'Duplication',
  reputation: 'Reputation',
  live: 'Live',
  recipe: 'Recipe',
};

/** One row per checker: did it run, what did it say, how long did it take. */
@Component({
  selector: 'sc-tools-table',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <table class="data">
      <thead>
        <tr>
          <th>Checker</th>
          <th>Kind</th>
          <th>Result</th>
          <th class="num">Critical/high</th>
          <th class="num">Findings</th>
          <th class="num">Score</th>
          <th class="num">Time</th>
        </tr>
      </thead>
      <tbody>
        @for (r of ordered(); track r.tool) {
          <tr [class.dim]="r.status !== 'ok'">
            <td>
              <strong>{{ r.display }}</strong>
            </td>
            <td class="muted">{{ kind(r.kind) }}</td>
            <td>
              @switch (r.status) {
                @case ('ok') {
                  <span [class]="tone(r.verdict)">{{ r.verdict || 'ran' }}</span>
                  @if (r.reason) {
                    <span class="reason">{{ r.reason }}</span>
                  }
                }
                @case ('error') {
                  <span class="st err">error</span> <span class="reason">{{ r.reason }}</span>
                }
                @default {
                  <span class="st skip">skipped</span> <span class="reason">{{ r.reason }}</span>
                  @if (startable().includes(r.tool)) {
                    <button class="btn small run" (click)="start.emit(r.tool)">Run…</button>
                  }
                }
              }
            </td>
            <td class="num">{{ r.status === 'ok' ? r.counts.critical + r.counts.high : '' }}</td>
            <td class="num">{{ r.status === 'ok' ? r.findings.length : '' }}</td>
            <td class="num">{{ r.score === null ? '' : (r.score | number: '1.0-0') }}</td>
            <td class="num muted">
              {{ r.duration_s ? (r.duration_s | number: '1.0-1') + 's' : '' }}
            </td>
          </tr>
        }
      </tbody>
    </table>
  `,
  styles: `
    tr.dim td {
      color: var(--ink-3);
    }
    .st {
      font-size: 12px;
      font-weight: 600;
      padding: 1px 7px;
      border-radius: 4px;
      background: var(--hover);
    }
    .st.good {
      color: var(--good-ink);
      background: color-mix(in srgb, var(--good) 12%, transparent);
    }
    .st.warn {
      color: var(--warning-ink);
      background: color-mix(in srgb, var(--warning) 14%, transparent);
    }
    .st.bad {
      color: var(--critical-ink);
      background: color-mix(in srgb, var(--critical) 12%, transparent);
    }
    .st.err {
      color: var(--critical-ink);
      background: color-mix(in srgb, var(--critical) 12%, transparent);
    }
    .st.skip {
      color: var(--ink-3);
    }
    .run {
      margin-top: 6px;
    }
    .reason {
      display: block;
      font-size: 12px;
      margin-top: 3px;
      color: var(--ink-3);
      max-width: 520px;
      word-break: break-word;
    }
  `,
  imports: [DecimalPipe],
})
export class ToolsTable {
  readonly runs = input.required<readonly ToolRun[]>();
  /** Checkers that run only when started by hand (agent runs in Docker); their skipped rows get a Run… button. */
  readonly startable = input<readonly string[]>([]);
  readonly start = output<string>();
  protected readonly ordered = computed(() => {
    const rank = (r: ToolRun) => (r.status === 'ok' ? 0 : r.status === 'error' ? 1 : 2);
    return [...this.runs()].sort((a, b) => rank(a) - rank(b));
  });

  protected kind(k: string): string {
    return KIND_LABEL[k] ?? k;
  }

  protected tone(verdict: string): string {
    return 'st ' + verdictTone(verdict);
  }
}
