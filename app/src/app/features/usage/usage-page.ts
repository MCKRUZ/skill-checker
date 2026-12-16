import { ChangeDetectionStrategy, Component, effect, inject, signal } from '@angular/core';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { DayRange, TokenState } from '../../core/token-models';
import { TokensStore } from '../../core/tokens.store';
import { ExternalLink } from '../../shared/external-link';
import { UsageActivity } from './usage-activity';
import { UsageProjects } from './usage-projects';
import { UsageSessions } from './usage-sessions';
import { RANGES, bytesText, whenText } from './usage-words';

type View = 'activity' | 'sessions' | 'projects';

const VIEWS: readonly { readonly id: View; readonly label: string }[] = [
  { id: 'activity', label: 'Activity' },
  { id: 'sessions', label: 'Sessions' },
  { id: 'projects', label: 'Projects' },
];

/**
 * What Claude Code used: tokens from its session logs, priced at API rates. The first read of the logs waits for the
 * user, because it can be many gigabytes; after that each start of the app reads only what is new.
 */
@Component({
  selector: 'sc-usage-page',
  imports: [UsageActivity, UsageSessions, UsageProjects, ExternalLink],
  templateUrl: './usage-page.html',
  styleUrls: ['./usage-common.scss', './usage-page.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class UsagePage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  protected readonly tokens = inject(TokensStore);

  protected readonly state = signal<TokenState | null>(null);
  protected readonly days = signal<DayRange>(30);
  protected readonly view = signal<View>('activity');
  protected readonly project = signal<string | null>(null);
  protected readonly ranges = RANGES;
  protected readonly views = VIEWS;
  protected readonly bytesText = bytesText;
  protected readonly whenText = whenText;

  constructor() {
    effect(() => {
      this.tokens.changed();
      void this.load();
    });
  }

  private async load(): Promise<void> {
    try {
      this.state.set(await this.engine.call<TokenState>('tokens.state'));
    } catch (e) {
      this.notify.error('Could not see how much of the logs is read', e);
    }
  }

  protected show(view: View): void {
    this.view.set(view);
    if (view !== 'sessions') this.project.set(null);
  }

  protected sessionsOf(project: string): void {
    this.project.set(project);
    this.view.set('sessions');
  }

  protected async read(): Promise<void> {
    await this.tokens.read();
  }
}
