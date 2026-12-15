import { ChangeDetectionStrategy, Component, effect, inject, input, signal } from '@angular/core';
import { Engine } from '../../core/engine';

interface FileEntry {
  readonly path: string;
  readonly size: number;
}

interface FileText {
  readonly path: string;
  readonly text: string;
  readonly truncated: boolean;
  readonly binary: boolean;
}

/** The files of one skill version, read-only. Contents are shown as plain text, never rendered. */
@Component({
  selector: 'sc-files-view',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="files card">
      <ul class="list" aria-label="Files">
        @for (f of files(); track f.path) {
          <li>
            <button [class.on]="open()?.path === f.path" (click)="read(f.path)">
              <span class="path">{{ f.path }}</span
              ><span class="faint size">{{ kb(f.size) }}</span>
            </button>
          </li>
        }
      </ul>
      <div class="viewer">
        @if (open(); as o) {
          <div class="bar mono">
            {{ o.path }}
            @if (o.truncated) {
              <span class="faint"> (first 500 KB)</span>
            }
          </div>
          @if (o.binary) {
            <p class="empty">Binary file; not shown.</p>
          } @else {
            <pre>{{ o.text }}</pre>
          }
        } @else {
          <p class="empty">Pick a file.</p>
        }
      </div>
    </div>
  `,
  styles: `
    .files {
      display: grid;
      grid-template-columns: 260px minmax(0, 1fr);
      padding: 0;
      min-height: 420px;
      overflow: hidden;
    }
    .list {
      list-style: none;
      margin: 0;
      padding: 8px;
      border-right: 1px solid var(--grid);
      overflow-y: auto;
      max-height: 70vh;
    }
    .list button {
      display: flex;
      width: 100%;
      gap: 8px;
      justify-content: space-between;
      font: inherit;
      font-size: 12.5px;
      text-align: left;
      background: none;
      border: 0;
      padding: 5px 8px;
      border-radius: 4px;
      cursor: pointer;
      color: var(--ink);
    }
    .list button:hover {
      background: var(--hover);
    }
    .list button.on {
      background: var(--accent-soft);
      /* Faint text inside the blue tint uses the secondary grey: the faint one is under 4.5:1 on it. */
      --ink-3: var(--ink-2);
      color: var(--accent);
    }
    .path {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .size {
      font-size: 12px;
      flex: none;
    }
    .viewer {
      min-width: 0;
      display: flex;
      flex-direction: column;
    }
    .bar {
      padding: 8px 14px;
      border-bottom: 1px solid var(--grid);
      color: var(--ink-2);
    }
    pre {
      margin: 0;
      padding: 14px;
      font-family: var(--mono);
      font-size: 12px;
      line-height: 1.55;
      white-space: pre-wrap;
      word-break: break-word;
      overflow-y: auto;
      max-height: 70vh;
    }
  `,
})
export class FilesView {
  readonly versionId = input.required<string>();
  private readonly engine = inject(Engine);
  protected readonly files = signal<readonly FileEntry[]>([]);
  protected readonly open = signal<FileText | null>(null);

  constructor() {
    effect(() => {
      const id = this.versionId();
      this.open.set(null);
      void this.engine.call<FileEntry[]>('versions.files', { version_id: id }).then((files) => {
        this.files.set(files);
        const main = files.find((f) => f.path === 'SKILL.md');
        if (main) void this.read(main.path);
      });
    });
  }

  protected async read(path: string): Promise<void> {
    this.open.set(
      await this.engine.call<FileText>('versions.read_file', {
        version_id: this.versionId(),
        path,
      }),
    );
  }

  protected kb(n: number): string {
    return n < 1024 ? `${n} B` : `${(n / 1024).toFixed(1)} KB`;
  }
}
