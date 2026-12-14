import { ChangeDetectionStrategy, Component, effect, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Engine } from '../../core/engine';
import { InstallsList } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SkillsStore } from '../../core/skills.store';
import { AgoPipe } from '../../shared/format';
import { VerdictBadge } from '../../shared/verdict-badge';

/** What is in the agent's skills folder: what skillcheck installed, and what got there some other way. */
@Component({
  selector: 'sc-installed-page',
  imports: [RouterLink, AgoPipe, VerdictBadge],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page">
      <div class="page-head">
        <div class="grow">
          <h1>Installed</h1>
          @if (list(); as l) {
            <p>
              Skills in <span class="mono">{{ l.root }}</span
              >. Change the folder in Settings.
            </p>
          }
        </div>
      </div>

      @if (list(); as l) {
        <section class="card">
          <h2>Installed by skillcheck</h2>
          @if (l.managed.length) {
            <table class="data">
              <thead>
                <tr>
                  <th>Skill</th>
                  <th>Version</th>
                  <th>Verdict at install</th>
                  <th>Installed</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                @for (i of l.managed; track i.id) {
                  <tr>
                    <td>
                      <a [routerLink]="['/skills', i.skill_id]">{{ i.skill_name }}</a>
                      @if (!i.present) {
                        <span class="warn">folder missing</span>
                      } @else if (i.modified) {
                        <span class="warn" title="The files no longer match what was installed"
                          >changed since install</span
                        >
                      }
                    </td>
                    <td>v{{ i.version_number }}</td>
                    <td><sc-verdict [verdict]="i.verdict" /></td>
                    <td class="muted">{{ i.installed_at | ago }}</td>
                    <td class="num">
                      <button class="btn small" (click)="uninstall(i.id, i.skill_name)">
                        Uninstall
                      </button>
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          } @else {
            <p class="faint">
              Nothing yet. Install a checked skill from its page, or turn on automatic install for
              skills that pass.
            </p>
          }
        </section>

        <section class="card">
          <h2>Other skills in the folder</h2>
          <p class="muted">
            These were not installed by skillcheck. Import one to check it like any other skill; the
            folder itself is not changed.
          </p>
          @if (l.others.length) {
            <ul class="others">
              @for (name of l.others; track name) {
                <li>
                  <span class="mono">{{ name }}</span>
                  <button
                    class="btn small"
                    (click)="importOne(l.root, name)"
                    [disabled]="importing().has(name)"
                  >
                    Import to check
                  </button>
                </li>
              }
            </ul>
          } @else {
            <p class="faint">None.</p>
          }
        </section>
      }
    </div>
  `,
  styles: `
    section + section {
      margin-top: 16px;
    }
    h2 {
      margin: 0 0 8px;
      font-size: 15px;
    }
    .warn {
      margin-left: 8px;
      font-size: 11.5px;
      color: var(--warning-ink);
    }
    .others {
      list-style: none;
      margin: 8px 0 0;
      padding: 0;
      display: grid;
      gap: 6px;
    }
    .others li {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      padding: 4px 0;
      border-bottom: 1px solid var(--grid);
    }
  `,
})
export class InstalledPage {
  private readonly engine = inject(Engine);
  private readonly store = inject(SkillsStore);
  private readonly notify = inject(Notifier);
  protected readonly list = signal<InstallsList | null>(null);
  protected readonly importing = signal<ReadonlySet<string>>(new Set());

  constructor() {
    effect(() => {
      this.store.changed();
      void this.load();
    });
  }

  private async load(): Promise<void> {
    try {
      this.list.set(await this.engine.call<InstallsList>('installs.list'));
    } catch (e) {
      this.notify.error('Could not read the skills folder', e);
    }
  }

  protected async uninstall(id: string, name: string): Promise<void> {
    if (
      !confirm(
        `Uninstall ${name}? Its folder is moved to a backup and any folder it replaced is put back.`,
      )
    )
      return;
    try {
      await this.engine.call('installs.uninstall', { install_id: id });
      this.notify.info(`Uninstalled ${name}`, 'The installed copy was moved to a backup.');
      await this.load();
    } catch (e) {
      this.notify.error('Uninstall failed', e);
    }
  }

  protected async importOne(root: string, name: string): Promise<void> {
    this.importing.update((s) => new Set([...s, name]));
    try {
      await this.store.import(`${root}/${name}`);
      this.notify.info(`Importing ${name}`, 'It appears on the Workflow board.');
    } finally {
      this.importing.update((s) => new Set([...s].filter((n) => n !== name)));
    }
  }
}
