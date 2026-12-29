import { DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { ToolRun } from '../../core/models';
import { GridColumn } from '../../shared/data-grid/grid-model';
import { FilterButton } from '../../shared/filters/filter-button';
import { FilterChips } from '../../shared/filters/filter-chips';
import { FilterState } from '../../shared/filters/filter-state';
import { verdictTone } from './verdict-tone';

const KIND_LABEL: Record<string, string> = {
  security: 'Security',
  quality: 'Quality',
  efficiency: 'Efficiency',
  dedup: 'Duplication',
  reputation: 'Reputation',
  live: 'Live',
  recipe: 'Recipe',
};

const ok = (r: ToolRun) => r.status === 'ok';
/** The result in the words the row shows. */
const result = (r: ToolRun) =>
  ok(r) ? r.verdict || 'ran' : r.status === 'error' ? 'error' : 'skipped';
const serious = (r: ToolRun) => r.counts.critical + r.counts.high;

const COLUMNS: readonly GridColumn<ToolRun>[] = [
  { id: 'checker', header: 'Checker', value: (r) => r.display, filter: 'text' },
  { id: 'kind', header: 'Kind', value: (r) => KIND_LABEL[r.kind] ?? r.kind, filter: 'choice' },
  { id: 'result', header: 'Result', value: result, filter: 'choice' },
  {
    id: 'serious',
    header: 'Critical/high',
    value: (r) => (ok(r) ? serious(r) : null),
    filter: 'number',
  },
  {
    id: 'findings',
    header: 'Findings',
    value: (r) => (ok(r) ? r.findings.length : null),
    filter: 'number',
  },
  {
    id: 'score',
    header: 'Score',
    value: (r) => r.score,
    filter: 'number',
    ranges: [
      { label: 'Under 50', min: null, max: 49.9 },
      { label: '80 or more', min: 80, max: null },
    ],
  },
  {
    id: 'time',
    header: 'Time',
    value: (r) => r.duration_s || null,
    filter: 'number',
    unit: 'seconds',
    ranges: [
      { label: '10 or more', min: 10, max: null },
      { label: '60 or more', min: 60, max: null },
    ],
  },
];

/** One row per checker: did it run, what did it say, how long did it take. */
@Component({
  selector: 'sc-tools-table',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <sc-filter-chips class="above" [filters]="filters" />
    <table class="data">
      <thead>
        <tr>
          <th>Checker <sc-filter-button [filters]="filters" column="checker" /></th>
          <th>Kind <sc-filter-button [filters]="filters" column="kind" /></th>
          <th>Result <sc-filter-button [filters]="filters" column="result" /></th>
          <th class="num">
            Critical/high <sc-filter-button [filters]="filters" column="serious" />
          </th>
          <th class="num">Findings <sc-filter-button [filters]="filters" column="findings" /></th>
          <th class="num">Score <sc-filter-button [filters]="filters" column="score" /></th>
          <th class="num">Time <sc-filter-button [filters]="filters" column="time" /></th>
        </tr>
      </thead>
      <tbody>
        @for (r of filters.kept(); track r.tool) {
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
    .reason {
      display: block;
      font-size: 12px;
      margin-top: 3px;
      color: var(--ink-3);
      max-width: 520px;
      word-break: break-word;
    }
  `,
  imports: [DecimalPipe, FilterButton, FilterChips],
})
export class ToolsTable {
  readonly runs = input.required<readonly ToolRun[]>();
  readonly checkId = input.required<string>();
  protected readonly ordered = computed(() => {
    const rank = (r: ToolRun) => (r.status === 'ok' ? 0 : r.status === 'error' ? 1 : 2);
    return [...this.runs()].sort((a, b) => rank(a) - rank(b));
  });
  protected readonly filters = new FilterState(
    () => COLUMNS,
    () => this.ordered(),
    () => this.checkId(),
  );

  protected kind(k: string): string {
    return KIND_LABEL[k] ?? k;
  }

  protected tone(verdict: string): string {
    return 'st ' + verdictTone(verdict);
  }
}
