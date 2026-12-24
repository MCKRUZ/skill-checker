import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { OPUS, scaledUsd } from '../../core/claude-model-models';
import { ClaudeModelsStore } from '../../core/claude-models.store';
import { Engine } from '../../core/engine';
import { jobResult, settled } from '../../core/job-result';
import { Notifier } from '../../core/notifier';
import {
  FixDone,
  FixPreview,
  GradingDone,
  GradingEstimate,
  SetupFix,
  SetupRow,
  SetupView,
} from '../../core/setup-models';
import { ClaudeButton } from '../../shared/claude-button';
import { dollars } from '../../shared/format';
import {
  BASIS_TEXT,
  Column,
  STATE_TEXT,
  cell,
  columns,
  counts,
  gradeLine,
  groups,
} from './setup-words';

/** A fix waiting for a yes: what it will change, as its own page words it. */
interface Pending {
  readonly fix: SetupFix;
  readonly name: string;
  readonly preview: FixPreview;
}

/** The last fix made here, for the Undo bar. */
interface Done {
  readonly text: string;
  readonly undo: FixDone['undo'] | null;
  /** Where to put it back when Undo isn't offered here. */
  readonly page: { readonly path: string; readonly label: string } | null;
}

const PAGES: Readonly<Record<string, { path: string; label: string }>> = {
  server_off: { path: '/servers', label: 'MCP servers' },
  plugin_off: { path: '/plugins', label: 'Plugins' },
};

/**
 * Everything that makes Claude Code slower or costlier here, each with why it matters and what to do. Fixes are
 * only the switches skillcheck already has, previewed first and undone the same way. Grading costs money, so it is
 * off until switched on in Settings and runs only when asked here.
 */
@Component({
  selector: 'sc-setup-page',
  imports: [ClaudeButton, RouterLink],
  templateUrl: './setup-page.html',
  styleUrl: './setup-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class SetupPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly models = inject(ClaudeModelsStore);

  protected readonly view = signal<SetupView | null>(null);
  protected readonly failed = signal('');
  protected readonly busy = signal(false);
  protected readonly reading = signal(false);
  protected readonly pending = signal<Pending | null>(null);
  protected readonly done = signal<Done | null>(null);
  protected readonly gradeAsked = signal(false);

  protected readonly groups = computed(() => {
    const v = this.view();
    return v ? groups(v) : [];
  });
  protected readonly tally = computed(() => {
    const v = this.view();
    if (!v) return [];
    const n = counts(v);
    return (['bad', 'warn', 'unknown', 'good'] as const).map((state) => ({
      state,
      n: n[state],
      text: STATE_TEXT[state],
    }));
  });
  protected readonly offText = computed(() =>
    (this.view()?.switched_off ?? []).map((s) => s.title).join(', '),
  );

  protected readonly STATE_TEXT = STATE_TEXT;
  protected readonly BASIS_TEXT = BASIS_TEXT;
  protected readonly columns = columns;
  protected readonly cell = cell;
  protected readonly gradeLine = gradeLine;
  protected readonly dollars = dollars;

  constructor() {
    void this.load();
  }

  private async load(): Promise<void> {
    try {
      this.view.set(await this.engine.call<SetupView>('setup.view'));
      this.failed.set('');
    } catch (e) {
      this.failed.set(e instanceof Error ? e.message : String(e));
    }
  }

  /** Read the replies Claude Code logged since the last read, then judge everything again. */
  protected async readLogs(): Promise<void> {
    if (this.reading()) return;
    this.reading.set(true);
    try {
      const got = await jobResult(this.engine, 'tokens.scan', {});
      if (got.status === 'error') this.notify.error('Could not read the logs', got.error);
      await this.load();
    } catch (e) {
      this.notify.error('Could not read the logs', e);
    } finally {
      this.reading.set(false);
    }
  }

  protected rowName(row: SetupRow): string {
    return String(row['name'] ?? row['command'] ?? row['title'] ?? '');
  }

  protected async ask(fix: SetupFix, name: string): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    try {
      const preview = await this.engine.call<FixPreview>('setup.preview', { fix });
      if (preview.allowed) this.pending.set({ fix, name, preview });
      else this.notify.error('This can’t be changed here', preview.reason ?? '');
    } catch (e) {
      this.notify.error('Could not check that change', e);
    } finally {
      this.busy.set(false);
    }
  }

  protected async confirm(): Promise<void> {
    const p = this.pending();
    if (!p || this.busy()) return;
    this.busy.set(true);
    try {
      const got = await settled<FixDone>(this.engine, 'setup.fix', { fix: p.fix });
      if (got.job && got.job.status !== 'done') {
        this.notify.error('That didn’t work', got.job.error);
      } else {
        this.done.set({
          text: `${p.fix.label}: ${p.name}`,
          undo: got.answer.undo ?? null,
          page: got.answer.undo ? null : (PAGES[p.fix.kind] ?? null),
        });
      }
      this.pending.set(null);
      await this.load();
    } catch (e) {
      this.notify.error('That didn’t work', e);
    } finally {
      this.busy.set(false);
    }
  }

  protected async undo(): Promise<void> {
    const u = this.done()?.undo;
    if (!u || this.busy()) return;
    this.busy.set(true);
    try {
      const got = await settled(this.engine, u.route, { change_id: u.change_id });
      if (got.job && got.job.status !== 'done')
        this.notify.error('Undo didn’t work', got.job.error);
      else {
        this.done.set(null);
        this.notify.good('Undone');
      }
      await this.load();
    } catch (e) {
      this.notify.error('Undo didn’t work', e);
    } finally {
      this.busy.set(false);
    }
  }

  /**
   * What grading every ungraded session would cost with a model, never past the limit. The engine quotes each
   * session at Opus 5.5 prices; this scales that to the model chosen.
   */
  protected gradePrice(g: GradingEstimate): (model: string) => number | null {
    return (model) => {
      const each = scaledUsd(this.models.view()?.models ?? [], g.each_usd, OPUS, model);
      return each === null ? null : Math.min(g.limit_usd, each * g.ungraded);
    };
  }

  protected async grade(g: GradingEstimate, model: string): Promise<void> {
    if (this.busy() || !g.enabled) return;
    this.busy.set(true);
    this.gradeAsked.set(false);
    try {
      const got = await jobResult<GradingDone>(this.engine, 'grading.run', { model });
      if (got.status === 'error') this.notify.error('Grading stopped', got.error);
      else {
        const r = got.result;
        this.notify.good(
          `Graded ${r.graded} ${r.graded === 1 ? 'session' : 'sessions'} for ${dollars(r.spent_usd) || '$0'}` +
            (r.stopped_at_limit ? ', and stopped at the limit' : ''),
        );
      }
      await this.load();
    } catch (e) {
      this.notify.error('Grading didn’t start', e);
    } finally {
      this.busy.set(false);
    }
  }

  protected numeric(c: Column): boolean {
    return ['tokens', 'dollars', 'when', 'ms', 'seconds'].includes(c.kind ?? '');
  }
}
