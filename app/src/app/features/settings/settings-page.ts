import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { Engine } from '../../core/engine';
import { Settings } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { BoxStatusView } from '../../shared/box-status';

interface Toggle {
  readonly key: 'llm' | 'live' | 'upload' | 'second_look_auto' | 'auto_improve' | 'auto_install';
  readonly title: string;
  readonly detail: string;
  readonly cost: string;
}

const TOGGLES: readonly Toggle[] = [
  {
    key: 'llm',
    title: 'Use LLM analysis',
    detail:
      'Adds the trigger-routing test, SkillScan predict, SkillSpector LLM review and SkillEvaluator dedup, and a one-line summary of each MCP server you test.',
    cost: 'Sends skill text, and a tested MCP server’s tool list, to a model (your Claude Code sign-in when available). Costs tokens.',
  },
  {
    key: 'second_look_auto',
    title: 'Clear false alarms automatically',
    detail:
      'Claude reads the code behind each security warning on a skill that would not pass. With this on, a warning it proves to be a false alarm stops counting, but only on skills you surely made. On any other skill it only suggests.',
    cost: 'Needs LLM analysis. You can undo any of them in the report, and the verdict without them always shows.',
  },
  {
    key: 'live',
    title: 'Run live evaluations',
    detail:
      'Lets tools you add yourself run the skill with a real agent. No built-in checker needs this.',
    cost: 'Can be slow and cost tokens, depending on the tool.',
  },
  {
    key: 'upload',
    title: 'Allow uploads to vendors',
    detail: 'Lets tools you add yourself scan in the cloud. No built-in checker needs this.',
    cost: 'The full skill contents leave this computer.',
  },
  {
    key: 'auto_improve',
    title: 'Improve automatically in the workflow',
    detail:
      'When a workflow run finds issues (verdict Review), a maker writes a fixed version and it is checked again.',
    cost: 'Uses the maker below; each attempt costs tokens.',
  },
  {
    key: 'auto_install',
    title: 'Install automatically in the workflow',
    detail:
      'When a workflow run ends with a Pass verdict, the skill is copied into your skills folder.',
    cost: 'Only Pass installs this way; Review always waits for you. Anything replaced is backed up.',
  },
];

@Component({
  selector: 'sc-settings-page',
  imports: [BoxStatusView],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './settings-page.html',
  styleUrl: './settings-page.scss',
})
export class SettingsPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  protected readonly toggles = TOGGLES;
  protected readonly settings = signal<Settings | null>(null);
  protected readonly home = signal('');

  constructor() {
    void this.engine.call<Settings>('settings.get').then((s) => this.settings.set(s));
    void this.engine.call<{ home: string }>('app.info').then((i) => this.home.set(i.home));
  }

  protected async save(changes: Partial<Settings>): Promise<void> {
    try {
      this.settings.set(await this.engine.call<Settings>('settings.update', { changes }));
    } catch (e) {
      this.notify.error('Setting not saved', e);
      this.settings.set(await this.engine.call<Settings>('settings.get'));
    }
  }

  protected setFlag(key: Toggle['key'], value: boolean): void {
    void this.save({ [key]: value });
  }

  protected saveNumber(
    key:
      | 'workers'
      | 'timeout'
      | 'max_improve_attempts'
      | 'maker_timeout'
      | 'maker_budget_usd'
      | 'box_limit_usd',
    raw: string,
  ): void {
    const n = Number(raw);
    const ok = key.endsWith('_usd') ? Number.isFinite(n) : Number.isInteger(n);
    if (ok) void this.save({ [key]: n });
  }
}
