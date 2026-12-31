import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { VersionDiff } from '../../core/models';

type LineKind = 'add' | 'del' | 'hunk' | 'head' | 'same';

/** What changed between a version and the one it came from, or `baseId`: changed files with their lines, as plain text. */
@Component({
  selector: 'sc-diff-view',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="card diff" aria-live="polite">
      @if (error(); as e) {
        <p class="muted">{{ e }}</p>
      } @else if (diff(); as d) {
        <header>
          <h3>v{{ d.base_number }} → v{{ d.version_number }}</h3>
          <span class="faint">{{ summary() }}</span>
        </header>
        @for (f of d.files; track f.path) {
          <details [open]="d.files.length <= 4">
            <summary>
              <span class="status" [attr.data-status]="f.status">{{ f.status }}</span>
              <span class="mono path">{{ f.path }}</span>
              @if (!f.binary) {
                <span class="counts"
                  ><span class="plus">+{{ f.added }}</span>
                  <span class="minus">−{{ f.removed }}</span></span
                >
              }
            </summary>
            @if (f.binary) {
              <p class="muted note">Binary or very large file; lines not shown.</p>
            } @else if (!f.diff) {
              <p class="muted note">
                Only line endings or the final newline changed; no text changed.
              </p>
            } @else {
              @if (f.line_endings_changed) {
                <p class="muted note">
                  Line endings also changed (Windows ↔ Unix); that is not shown line by line.
                </p>
              }
              <pre>@for (l of lines(f.diff); track $index) {<span [class]="l.kind">{{ l.text }}</span>}</pre>
              @if (f.truncated) {
                <p class="muted note">Only the first 4,000 lines of this diff are shown.</p>
              }
            }
          </details>
        } @empty {
          <p class="muted">No files changed.</p>
        }
      } @else {
        <p class="muted">Comparing…</p>
      }
    </section>
  `,
  styles: `
    .diff {
      margin-top: 16px;
    }
    header {
      display: flex;
      align-items: baseline;
      gap: 12px;
      margin-bottom: 8px;
    }
    h3 {
      margin: 0;
    }
    details {
      border-top: 1px solid var(--grid);
    }
    summary {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 8px 0;
      cursor: pointer;
    }
    .path {
      flex: 1;
      overflow-wrap: anywhere;
    }
    .status {
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      padding: 1px 6px;
      border-radius: var(--radius-sm);
      background: var(--hover);
    }
    .status[data-status='added'] {
      color: var(--good-ink);
    }
    .status[data-status='removed'] {
      color: var(--critical-ink);
    }
    .plus {
      color: var(--good-ink);
    }
    .minus {
      color: var(--critical-ink);
    }
    pre {
      margin: 0 0 12px;
      padding: 8px 0;
      overflow-x: auto;
      font-family: var(--mono);
      font-size: 12px;
      background: var(--surface-2);
      border-radius: var(--radius-sm);
    }
    pre span {
      display: block;
      padding: 0 12px;
      white-space: pre;
    }
    .add {
      background: color-mix(in srgb, var(--good) 14%, transparent);
    }
    .del {
      background: color-mix(in srgb, var(--critical) 14%, transparent);
    }
    .hunk {
      color: var(--ink-3);
    }
    .head {
      color: var(--ink-3);
      font-weight: 600;
    }
    .note {
      margin: 4px 0 12px;
    }
  `,
})
export class DiffView {
  private readonly engine = inject(Engine);
  readonly versionId = input.required<string>();
  /** The version to compare with; '' for the one it was made from. */
  readonly baseId = input('');
  protected readonly diff = signal<VersionDiff | null>(null);
  protected readonly error = signal('');

  protected readonly summary = computed(() => {
    const s = this.diff()?.summary;
    if (!s) return '';
    return [
      s.changed && `${s.changed} changed`,
      s.added && `${s.added} added`,
      s.removed && `${s.removed} removed`,
    ]
      .filter(Boolean)
      .join(' · ');
  });

  constructor() {
    effect(() => {
      const id = this.versionId();
      const base = this.baseId() || undefined;
      this.diff.set(null);
      this.error.set('');
      this.engine.call<VersionDiff>('versions.diff', { version_id: id, base_id: base }).then(
        (d) => this.diff.set(d),
        (e: unknown) => this.error.set(e instanceof Error ? e.message : String(e)),
      );
    });
  }

  protected lines(diff: string): { kind: LineKind; text: string }[] {
    return diff
      .split('\n')
      .filter((text, i, all) => text !== '' || i < all.length - 1)
      .map((text) => ({ kind: kindOf(text), text: text || ' ' }));
  }
}

function kindOf(line: string): LineKind {
  if (line.startsWith('+++') || line.startsWith('---')) return 'head';
  if (line.startsWith('@@')) return 'hunk';
  if (line.startsWith('+')) return 'add';
  if (line.startsWith('-')) return 'del';
  return 'same';
}
