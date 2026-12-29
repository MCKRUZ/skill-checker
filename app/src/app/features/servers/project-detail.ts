import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { ServerProject } from '../../core/server-models';
import { EntryAction, ProjectEntry, entryActions } from './project-view';
import { ClaudeModelMenu } from '../../shared/claude-model-menu';
import { ACTION_LABEL, SUMMARY_HINT, ServerAsk, TestAsk } from './server-detail';
import { copyLabel } from './server-groups';
import { ProjectNames, aboutLine, nameParts, stateWords, testWords, tokenText } from './server-words';
import type { LeaveAsk } from './waiting-choices';

/**
 * Every MCP server as one project sees it: the copy that loads there, its status and context cost, and switches
 * that change this project only.
 */
@Component({
  selector: 'sc-project-detail',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './project-detail.html',
  styleUrl: './project-detail.scss',
  imports: [ClaudeModelMenu],
})
export class ProjectDetail {
  readonly project = input.required<ServerProject>();
  readonly entries = input.required<readonly ProjectEntry[]>();
  readonly names = input.required<ProjectNames>();
  readonly busy = input(false);
  /** Keys of copies whose connection test is running. */
  readonly testing = input<ReadonlySet<string>>(new Set());
  readonly ask = output<ServerAsk>();
  readonly test = output<TestAsk>();
  readonly leave = output<LeaveAsk>();

  protected readonly labels = ACTION_LABEL;
  protected readonly nameParts = nameParts;
  protected readonly stateWords = stateWords;
  protected readonly testWords = testWords;
  protected readonly tokens = tokenText;
  protected readonly copyLabel = copyLabel;
  protected readonly aboutLine = aboutLine;

  protected readonly starts = computed(() => this.entries().filter((e) => e.state === 'on').length);
  protected readonly rows = computed(() =>
    this.entries().map((e) => ({
      ...e,
      actions: entryActions(e, this.project().path),
      waitingActions: e.waiting
        ? entryActions({ copy: e.waiting.server, state: 'pending' }, this.project().path)
        : [],
    })),
  );

  protected open(event: Event, a: EntryAction): void {
    if (this.busy()) return;
    const opener = event.currentTarget instanceof HTMLElement ? event.currentTarget : null;
    this.ask.emit({ server: a.server, action: a.action, scope: a.scope, opener });
  }

  protected readonly summaryHint = SUMMARY_HINT;

  protected startTest(event: Event, e: ProjectEntry, model: string): void {
    if (this.testing().has(e.copy.key)) return;
    const opener = event.currentTarget instanceof HTMLElement ? event.currentTarget : null;
    this.test.emit({ server: e.copy, opener, model });
  }
}
