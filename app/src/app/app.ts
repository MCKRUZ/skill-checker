import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { ActivityStore } from './core/activity.store';
import { Engine } from './core/engine';
import { SkillsStore } from './core/skills.store';
import { ActivityPanel } from './layout/activity-panel';
import { Toasts } from './layout/toasts';

interface NavItem {
  readonly path: string;
  readonly label: string;
  readonly icon: string;
}

/** Icon paths (24x24, stroke) for the navigation. */
const ICONS = {
  flow: 'M4 6h5v5H4zM15 13h5v5h-5zM9 8.5h3.5a2 2 0 0 1 2 2V13',
  find: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4',
  tools: 'M14.7 6.3a4 4 0 0 0-5.4 5.4L4 17v3h3l5.3-5.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z',
  installed: 'M12 4v11M7 10l5 5 5-5M5 20h14',
  settings:
    'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM4 12h2M18 12h2M12 4v2M12 18v2M6.3 6.3l1.4 1.4M16.3 16.3l1.4 1.4M6.3 17.7l1.4-1.4M16.3 7.7l1.4-1.4',
  recipes: 'M6 4h9l3 3v13H6zM9 10h6M9 14h6M9 18h3',
  plugins: 'M9 3v5M15 3v5M6 8h12v4a6 6 0 0 1-12 0zM12 18v3',
  servers: 'M4 4h16v7H4zM4 13h16v7H4zM8 7.5h1M8 16.5h1',
};

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, RouterLink, RouterLinkActive, ActivityPanel, Toasts],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App {
  protected readonly engine = inject(Engine);
  protected readonly activity = inject(ActivityStore);
  protected readonly skills = inject(SkillsStore);
  protected readonly icons = ICONS;
  protected readonly showActivity = signal(false);
  protected readonly nav: readonly NavItem[] = [
    { path: '/workflow', label: 'Workflow', icon: ICONS.flow },
    { path: '/discover', label: 'Find & import', icon: ICONS.find },
    { path: '/installed', label: 'Installed', icon: ICONS.installed },
    { path: '/plugins', label: 'Plugins', icon: ICONS.plugins },
    { path: '/servers', label: 'Tool servers', icon: ICONS.servers },
    { path: '/tools', label: 'Tools', icon: ICONS.tools },
    { path: '/recipes', label: 'Tool recipes', icon: ICONS.recipes },
    { path: '/settings', label: 'Settings', icon: ICONS.settings },
  ];
  protected readonly runningCount = computed(() => this.activity.running().length);

  protected async restart(): Promise<void> {
    await this.engine.restart();
    await this.skills.refresh();
  }
}
