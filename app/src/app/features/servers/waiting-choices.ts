import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { Server, ServerAction } from '../../core/server-models';
import type { ServerAsk } from './server-detail';
import { ProjectNames, projectName } from './server-words';
import { WaitingCopy, runsLine, sameSetup, waitingCopies } from './waiting';

/** Stop asking about a project's copy, or ask again. */
export interface LeaveAsk {
  readonly server: Server;
  readonly left: boolean;
}

/**
 * The decisions one server waits on, a line per project, whichever copy the detail pane shows: approve the project's
 * copy, reject it, or leave it undecided. Approve and Reject open the usual preview first.
 */
@Component({
  selector: 'sc-waiting-choices',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './waiting-choices.html',
  styleUrl: './waiting-choices.scss',
})
export class WaitingChoices {
  /** Every copy of the server. */
  readonly copies = input.required<readonly Server[]>();
  readonly names = input.required<ProjectNames>();
  readonly busy = input(false);
  readonly ask = output<ServerAsk>();
  readonly leave = output<LeaveAsk>();

  protected readonly rows = computed(() =>
    waitingCopies(this.copies()).map((w) => ({
      ...w,
      name: projectName(w.project, this.names()),
      runs: runsLine(w.server),
      yours: w.runsNow ? runsLine(w.runsNow) : '',
      same: !!w.runsNow && sameSetup(w.server, w.runsNow),
    })),
  );
  protected readonly title = computed(() =>
    this.rows().every((r) => r.left) ? 'You left these as they are' : 'Your choice',
  );
  protected readonly optional = computed(() => this.rows().some((r) => r.runsNow));

  protected open(event: Event, row: WaitingCopy, action: ServerAction): void {
    if (this.busy()) return;
    const opener = event.currentTarget instanceof HTMLElement ? event.currentTarget : null;
    this.ask.emit({ server: row.server, action, scope: row.project, opener });
  }
}
