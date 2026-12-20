import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { Check, CheckReport, SEVERITIES, SkillResult } from '../../core/models';
import { AgoPipe } from '../../shared/format';
import { ScoreMeter } from '../../shared/score-meter';
import { VerdictBadge } from '../../shared/verdict-badge';
import { CostPanel } from './cost-panel';
import { FindingsTable } from './findings-table';
import { LookPanel } from './look-panel';
import { ToolsTable } from './tools-table';

const CATEGORY: Record<string, string> = {
  prompt_injection: 'Prompt injection',
  hidden_behavior: 'Hidden behaviour',
  exfiltration: 'Data exfiltration',
  credential_access: 'Credential access',
  code_execution: 'Dangerous code execution',
  remote_payload: 'Remote payload',
  obfuscation: 'Obfuscation',
  secrets: 'Secrets / PII',
  privacy: 'Personal details',
  supply_chain: 'Supply chain',
  privilege: 'Privilege',
  network: 'Network egress',
  structure: 'Structure & spec',
  discoverability: 'Trigger & description',
  content: 'Content quality',
  efficiency: 'Token efficiency',
  duplication: 'Duplication',
  license: 'License',
  reputation: 'Reputation',
  other: 'Other',
};

/** A finished check: the verdict and why, the scores, what it costs, agreed issues, the consensus grid, each tool, and
 * every finding. */
@Component({
  selector: 'sc-report-view',
  imports: [VerdictBadge, ScoreMeter, CostPanel, LookPanel, ToolsTable, FindingsTable, AgoPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './report-view.html',
  styleUrl: './report-view.scss',
})
export class ReportView {
  readonly result = input.required<SkillResult>();
  readonly check = input.required<Check>();
  /** A finding was marked or unmarked: the same check, scored again. */
  readonly changed = output<CheckReport>();

  /** Checkers this run was limited to; empty for a full check. A partial check never sets the verdict. */
  protected readonly only = computed(() => this.check().options?.only ?? []);
  protected readonly ran = computed(
    () => this.result().runs.filter((r) => r.status === 'ok').length,
  );
  protected readonly skipped = computed(
    () => this.result().runs.filter((r) => r.status === 'skipped').length,
  );
  protected readonly errored = computed(
    () => this.result().runs.filter((r) => r.status === 'error').length,
  );
  /** Warnings that don't count because someone read them: the owner, or the second look. */
  protected readonly cleared = computed(() => {
    const s = this.result().scores;
    return (s.checked_findings ?? 0) + (s.looked_findings ?? 0);
  });
  protected readonly clusters = computed(() => this.result().scores.clusters ?? []);
  protected readonly names = computed(() =>
    Object.fromEntries(this.result().runs.map((r) => [r.tool, r.display])),
  );

  /** category × tool, worst severity in each cell (only tools that reported something). */
  protected readonly grid = computed(() => {
    const m = this.result().scores.category_matrix ?? {};
    const tools = [...new Set(Object.values(m).flatMap((row) => Object.keys(row)))];
    const rows = Object.entries(m)
      .map(([cat, cells]) => ({ cat, label: CATEGORY[cat] ?? cat, cells }))
      .sort((a, b) => worst(a.cells) - worst(b.cells));
    return { tools, rows };
  });

  protected category(c: string): string {
    return CATEGORY[c] ?? c;
  }
}

function worst(cells: Readonly<Record<string, string>>): number {
  return Math.min(...Object.values(cells).map((s) => SEVERITIES.indexOf(s as never)));
}
