import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { CheckProgress } from '../../core/activity.store';

/** A check in flight: one line per checker as it starts and finishes. */
@Component({
  selector: 'sc-check-progress',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="card">
      <div class="head">
        <h2>Checking…</h2>
        <span class="muted">{{ progress().done }} of {{ progress().total }} checkers finished</span>
      </div>
      <div class="bar"><div [style.width.%]="pct()"></div></div>
      <ul>
        @for (t of tools(); track t.tool) {
          <li [class]="t.status">
            <span class="icon" aria-hidden="true">
              @switch (t.status) {
                @case ('running') {
                  <span class="spin"></span>
                }
                @case ('ok') {
                  ✓
                }
                @case ('error') {
                  ✕
                }
                @default {
                  –
                }
              }
            </span>
            <span class="name">{{ t.display }}</span>
            <span class="what faint">
              @switch (t.status) {
                @case ('running') {
                  running
                }
                @case ('ok') {
                  {{ t.findings }} findings · {{ t.duration.toFixed(1) }}s
                }
                @case ('error') {
                  {{ t.reason }}
                }
                @default {
                  skipped: {{ t.reason }}
                }
              }
            </span>
          </li>
        }
      </ul>
    </div>
  `,
  styles: `
    .head {
      display: flex;
      align-items: baseline;
      gap: 12px;
    }
    .bar {
      height: 6px;
      background: var(--grid);
      border-radius: 3px;
      margin: 12px 0;
      overflow: hidden;
    }
    .bar div {
      height: 100%;
      background: var(--accent);
      transition: width 0.3s;
    }
    ul {
      list-style: none;
      padding: 0;
      margin: 0;
      columns: 2;
      column-gap: 28px;
    }
    li {
      display: flex;
      gap: 8px;
      align-items: baseline;
      padding: 4px 0;
      break-inside: avoid;
    }
    .icon {
      width: 16px;
      text-align: center;
      flex: none;
    }
    li.ok .icon {
      color: var(--good-ink);
    }
    li.error .icon {
      color: var(--critical-ink);
    }
    li.skipped {
      color: var(--ink-3);
    }
    .name {
      font-weight: 500;
      white-space: nowrap;
    }
    .what {
      font-size: 12px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .spin {
      display: inline-block;
      width: 11px;
      height: 11px;
      border: 2px solid var(--grid);
      border-top-color: var(--accent);
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
    }
    @keyframes spin {
      to {
        transform: rotate(360deg);
      }
    }
  `,
})
export class CheckProgressView {
  readonly progress = input.required<CheckProgress>();
  protected readonly pct = computed(() => {
    const p = this.progress();
    return p.total ? (100 * p.done) / p.total : 0;
  });
  protected readonly tools = computed(() => {
    const rank = { running: 0, error: 1, ok: 2, skipped: 3 } as const;
    return [...this.progress().tools].sort((a, b) => rank[a.status] - rank[b.status]);
  });
}
