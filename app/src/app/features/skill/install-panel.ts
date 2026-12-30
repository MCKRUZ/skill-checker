import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { ExistingCopy, Install, InstallDone, InstallPreview } from '../../core/models';
import { Notifier } from '../../core/notifier';

/** Shows exactly what installing a version would do, and installs it only on an explicit click. */
@Component({
  selector: 'sc-install-panel',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let p = plan();
    <div class="card panel" role="region" aria-label="Install">
      <h3>Install v{{ versionNumber() }}</h3>
      <p class="muted">
        Copies the skill to <code>{{ p.target_path }}</code>.
      </p>
      @if (p.exists && p.allowed !== 'no') {
        <div class="existing" role="radiogroup" aria-label="What to do with the copy already there">
          <p>
            {{
              p.replaces_install
                ? 'A version you installed from here is already there.'
                : 'A folder with that name is already there.'
            }}
          </p>
          <label>
            <input
              type="radio"
              name="existing"
              [checked]="existing() === 'archive'"
              (change)="existing.set('archive')"
            />
            <span
              >Archive it
              <span class="faint"
                >It moves to skillcheck's backups, and uninstalling puts it back.</span
              ></span
            >
          </label>
          <label>
            <input
              type="radio"
              name="existing"
              [checked]="existing() === 'replace'"
              (change)="existing.set('replace')"
            />
            <span
              >Install over it
              <span class="faint">It is deleted for good. {{ afterReplace() }}</span></span
            >
          </label>
        </div>
      }
      @if (p.changes; as c) {
        <p class="changes faint">
          {{ c.changed.length }} changed · {{ c.added.length }} added ·
          {{ c.removed.length }} removed
          @if (c.changed.length) {
            <span
              >({{ c.changed.slice(0, 4).join(', ') }}{{ c.changed.length > 4 ? '…' : '' }})</span
            >
          }
        </p>
      }
      @switch (p.allowed) {
        @case ('no') {
          <p class="bad">{{ p.reason }}</p>
        }
        @case ('override') {
          <label class="override">
            <input
              type="checkbox"
              [checked]="override()"
              (change)="override.set($any($event.target).checked)"
            />
            {{ p.reason }}
          </label>
        }
      }
      <div class="row">
        <button
          class="btn primary"
          [disabled]="busy() || p.allowed === 'no' || (p.allowed === 'override' && !override())"
          (click)="install()"
        >
          {{ action() }}
        </button>
        <button class="btn ghost" (click)="closed.emit()">Cancel</button>
      </div>
    </div>
  `,
  styles: `
    .panel {
      margin-bottom: 16px;
      border-left: 3px solid var(--accent);
    }
    h3 {
      margin: 0 0 6px;
      font-size: 15px;
    }
    code {
      font-family: var(--mono);
      font-size: 12px;
      overflow-wrap: anywhere;
    }
    .changes {
      font-size: 12.5px;
    }
    .existing {
      display: grid;
      gap: 8px;
      margin: 10px 0;
      font-size: 13px;
    }
    .existing p {
      margin: 0;
    }
    .existing label {
      display: flex;
      gap: 8px;
      align-items: flex-start;
    }
    .bad {
      color: var(--critical-ink);
      font-weight: 500;
    }
    .override {
      display: flex;
      gap: 8px;
      align-items: flex-start;
      margin: 10px 0;
      font-size: 13px;
    }
    .row {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 12px;
    }
  `,
})
export class InstallPanel {
  readonly plan = input.required<InstallPreview>();
  readonly versionNumber = input.required<number>();
  readonly closed = output<void>();
  readonly installed = output<Install>();
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  protected readonly override = signal(false);
  protected readonly busy = signal(false);
  protected readonly existing = signal<ExistingCopy>('archive');
  /** What uninstalling does after "Install over it": the replaced copy is gone, what was archived before it isn't. */
  protected readonly afterReplace = computed(() =>
    this.plan().replaces_install?.backup_path
      ? 'Uninstalling then puts back what was archived before it.'
      : 'Uninstalling then leaves nothing in its place.',
  );
  protected readonly action = computed(() => {
    if (!this.plan().exists) return 'Install';
    return this.existing() === 'archive' ? 'Archive and install' : 'Install over it';
  });

  protected async install(): Promise<void> {
    this.busy.set(true);
    try {
      const row = await this.engine.call<InstallDone>('installs.apply', {
        version_id: this.plan().version_id,
        override: this.override(),
        existing: this.existing(),
      });
      const left = row.leftover ? ` The old copy couldn't be deleted: ${row.leftover}` : '';
      this.notify.info('Installed', row.target_path + left);
      this.installed.emit(row);
    } catch (e) {
      this.notify.error('Install failed', e);
    } finally {
      this.busy.set(false);
    }
  }
}
