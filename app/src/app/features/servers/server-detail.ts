import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { DatePipe } from '@angular/common';
import { ClaudeModelMenu } from '../../shared/claude-model-menu';
import { Server, ServerAction } from '../../core/server-models';
import {
  ProjectNames,
  aboutSource,
  batchSummary,
  liveBatch,
  projectName,
  reachLine,
  rowAction,
  nameParts,
  stateWords,
  summaryHint,
  testWords,
  tokenText,
  transportWords,
} from './server-words';
import { copyLabel } from './server-groups';
import { LeaveAsk, WaitingChoices } from './waiting-choices';

/** A request to open the switch dialog; the dialog keeps its own copy of the server. */
export interface ServerAsk {
  readonly server: Server;
  readonly action: ServerAction;
  readonly scope: string;
  readonly opener: HTMLElement | null;
}

/** A request to test a server's connection, from the button that asked. */
export interface TestAsk {
  readonly server: Server;
  readonly opener: HTMLElement | null;
  /** The model for Claude's summary of what the server does, written after a test that reaches it. */
  readonly model: string;
}

/** The Test connection model menu's tooltip: Claude runs only after the test itself works. */
export const SUMMARY_HINT =
  'After a test that reaches the server, Claude writes one line on what it does, with this model';

export const ACTION_LABEL: Readonly<Record<ServerAction, string>> = {
  on: 'Turn on…',
  off: 'Turn off…',
  approve: 'Approve…',
  reject: 'Reject…',
};

/** Everything about one MCP server, as a datasheet, with its switches and history. */
@Component({
  selector: 'sc-server-detail',
  imports: [DatePipe, ClaudeModelMenu, WaitingChoices],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './server-detail.html',
  styleUrl: './server-detail.scss',
})
export class ServerDetail {
  readonly server = input.required<Server>();
  /** Every copy of this server, the shown one included; a picker appears when there is more than one. */
  readonly copies = input<readonly Server[]>([]);
  readonly names = input.required<ProjectNames>();
  readonly everywhere = input.required<string>();
  readonly busy = input(false);
  /** A connection test of this server is running. */
  readonly testing = input(false);
  /** Use LLM analysis is on, so a test also asks Claude what the server does. */
  readonly summaries = input(false);
  readonly ask = output<ServerAsk>();
  readonly undo = output<string>();
  readonly test = output<TestAsk>();
  readonly leave = output<LeaveAsk>();
  /** The key of the copy to show instead. */
  readonly pick = output<string>();

  protected readonly labels = ACTION_LABEL;
  protected readonly nameParts = nameParts;
  protected readonly copyLabel = copyLabel;
  protected readonly reachLine = reachLine;
  protected readonly transportWords = transportWords;
  protected readonly testWords = testWords;
  protected readonly tokens = tokenText;
  protected readonly aboutSource = aboutSource;
  protected readonly hint = computed(() => summaryHint(this.server().test, this.summaries()));

  protected readonly reach = computed(() => reachLine(this.server(), this.names()));
  protected readonly problems = computed(() =>
    this.server().notes.filter((n) => n.level === 'problem'),
  );
  protected readonly reviews = computed(() =>
    this.server().notes.filter((n) => n.level === 'review'),
  );
  protected readonly projectLabel = computed(() => {
    const p = this.server().project;
    return p ? projectName(p, this.names()) : '';
  });
  /** Head actions act where the server lives: its own project, or every project. */
  protected readonly headScope = computed(() => this.server().project ?? this.everywhere());
  protected readonly canApprove = computed(
    () => this.server().scope === 'project' && !!this.server().project,
  );
  private readonly stateSet = computed(() => new Set(Object.values(this.server().states)));
  protected readonly anyOn = computed(() => this.stateSet().has('on'));
  protected readonly anyOff = computed(() => this.stateSet().has('off'));
  protected readonly rows = computed(() => {
    const s = this.server();
    return Object.entries(s.states)
      .map(([path, state]) => {
        const action = rowAction(s, path, state);
        return {
          path,
          name: projectName(path, this.names()),
          words: stateWords[state],
          on: state === 'on',
          action,
          label: action ? ACTION_LABEL[action] : '',
        };
      })
      .sort((a, b) => a.name.localeCompare(b.name) || a.path.localeCompare(b.path));
  });
  protected readonly batches = computed(() =>
    batchSummary(this.server().changes, this.names()).map((b) => ({
      ...b,
      texts: b.rows.flatMap((r) => r.texts),
    })),
  );
  protected readonly live = computed(() => liveBatch(this.server().changes));

  protected open(event: Event, action: ServerAction | null, scope: string, blocked = false): void {
    if (!action || blocked || this.busy()) return;
    const opener = event.currentTarget instanceof HTMLElement ? event.currentTarget : null;
    this.ask.emit({ server: this.server(), action, scope, opener });
  }

  protected readonly summaryHint = SUMMARY_HINT;

  protected startTest(event: Event, model: string): void {
    if (this.testing()) return;
    const opener = event.currentTarget instanceof HTMLElement ? event.currentTarget : null;
    this.test.emit({ server: this.server(), opener, model });
  }

  protected undoChange(changeId: string): void {
    if (!this.busy()) this.undo.emit(changeId);
  }
}
