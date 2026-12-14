import { ChangeDetectionStrategy, Component, inject, input, output, signal } from '@angular/core';
import { Engine } from '../../core/engine';
import { Install, InstallPreview } from '../../core/models';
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
        Copies the skill to <code>{{ p.target_path }}</code
        >.
        @if (p.replaces_install) {
          The version installed now is moved to a backup, and comes back if you uninstall this one.
        } @else if (p.replaces_other) {
          A folder with that name is already there. It is moved to a backup, never deleted, and put
          back if you uninstall.
        }
      </p>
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
          Install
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
    }
    .changes {
      font-size: 12.5px;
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

  protected async install(): Promise<void> {
    this.busy.set(true);
    try {
      const row = await this.engine.call<Install>('installs.apply', {
        version_id: this.plan().version_id,
        override: this.override(),
      });
      this.notify.info('Installed', row.target_path);
      this.installed.emit(row);
    } catch (e) {
      this.notify.error('Install failed', e);
    } finally {
      this.busy.set(false);
    }
  }
}
