import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { NgTemplateOutlet } from '@angular/common';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, map } from 'rxjs';
import { ActivityStore } from './core/activity.store';
import { Engine } from './core/engine';
import { SkillsStore } from './core/skills.store';
import { TokensStore } from './core/tokens.store';
import { dollars, shortDollars } from './features/usage/usage-words';
import { ActivityPanel } from './layout/activity-panel';
import { Toasts } from './layout/toasts';
import {
  ICONS,
  NAV_GROUPS,
  NavMemory,
  SETTINGS_ITEM,
  loadNav,
  saveNav,
  toggled,
} from './layout/nav';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, RouterLink, RouterLinkActive, NgTemplateOutlet, ActivityPanel, Toasts],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App {
  protected readonly engine = inject(Engine);
  protected readonly activity = inject(ActivityStore);
  protected readonly skills = inject(SkillsStore);
  private readonly tokens = inject(TokensStore);
  protected readonly icons = ICONS;
  protected readonly showActivity = signal(false);
  protected readonly groups = NAV_GROUPS;
  protected readonly settingsItem = SETTINGS_ITEM;
  private readonly router = inject(Router);
  private readonly storage = typeof localStorage === 'undefined' ? null : localStorage;
  private readonly memory = signal<NavMemory>(loadNav(this.storage));
  protected readonly folded = computed(() => this.memory().folded);
  /** The page shown now, so a closed group still lists it. */
  private readonly url = toSignal(
    this.router.events.pipe(
      filter((e): e is NavigationEnd => e instanceof NavigationEnd),
      map((e) => e.urlAfterRedirects),
    ),
    { initialValue: this.router.url },
  );

  protected isOpen(id: string): boolean {
    return !this.memory().closed.includes(id);
  }

  /** Shown when its group is open, or when it is the page in view (so a closed group never hides where you are). */
  protected shows(groupId: string, path: string): boolean {
    return this.isOpen(groupId) || this.folded() || this.url().split(/[?#]/)[0].startsWith(path);
  }

  protected toggleGroup(id: string): void {
    this.remember({ ...this.memory(), closed: toggled(this.memory().closed, id) });
  }

  protected toggleFolded(): void {
    this.remember({ ...this.memory(), folded: !this.memory().folded });
  }

  private remember(memory: NavMemory): void {
    this.memory.set(memory);
    saveNav(this.storage, memory);
  }
  protected readonly runningCount = computed(() => this.activity.running().length);
  /** The last 30 days at API prices, beside "Usage", once the logs have been read. */
  protected readonly usageTotal = computed(() => {
    const badge = this.tokens.badge();
    if (!badge?.read) return null;
    return {
      text: shortDollars(badge.cost),
      title: `${dollars(badge.cost)} in the last 30 days at Claude's API prices`,
    };
  });

  protected async restart(): Promise<void> {
    await this.engine.restart();
    await this.skills.refresh();
  }
}
