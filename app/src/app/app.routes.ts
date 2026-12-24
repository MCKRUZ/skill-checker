import { Routes } from '@angular/router';

export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'overview' },
  {
    path: 'overview',
    title: 'Overview · skillcheck',
    loadComponent: () => import('./features/overview/overview-page').then((m) => m.OverviewPage),
  },
  {
    path: 'setup',
    title: 'Your setup · skillcheck',
    loadComponent: () => import('./features/setup/setup-page').then((m) => m.SetupPage),
  },
  {
    path: 'workflow',
    title: 'Workflow · skillcheck',
    loadComponent: () => import('./features/workflow/workflow-page').then((m) => m.WorkflowPage),
  },
  {
    path: 'skills/:id',
    title: 'Skill · skillcheck',
    loadComponent: () => import('./features/skill/skill-page').then((m) => m.SkillPage),
  },
  {
    path: 'discover',
    title: 'Find & import · skillcheck',
    loadComponent: () => import('./features/discover/discover-page').then((m) => m.DiscoverPage),
  },
  {
    path: 'skills',
    pathMatch: 'full',
    title: 'Skills · skillcheck',
    loadComponent: () => import('./features/skills/skills-page').then((m) => m.SkillsPage),
  },
  { path: 'installed', redirectTo: 'skills' },
  {
    path: 'agents',
    title: 'Agents · skillcheck',
    data: { kind: 'agents' },
    loadComponent: () => import('./features/parts/parts-page').then((m) => m.PartsPage),
  },
  {
    path: 'commands',
    title: 'Commands · skillcheck',
    data: { kind: 'commands' },
    loadComponent: () => import('./features/parts/parts-page').then((m) => m.PartsPage),
  },
  {
    path: 'hooks',
    title: 'Hooks · skillcheck',
    loadComponent: () => import('./features/hooks/hooks-page').then((m) => m.HooksPage),
  },
  {
    path: 'memory/review',
    title: 'Review with Claude · skillcheck',
    loadComponent: () =>
      import('./features/memory/review/review-page').then((m) => m.ReviewPage),
  },
  {
    path: 'memory',
    title: 'Memory & rules · skillcheck',
    loadComponent: () => import('./features/memory/memory-page').then((m) => m.MemoryPage),
  },
  {
    path: 'permissions',
    title: 'Permissions · skillcheck',
    loadComponent: () =>
      import('./features/permissions/permissions-page').then((m) => m.PermissionsPage),
  },
  {
    path: 'profiles',
    title: 'Profiles · skillcheck',
    loadComponent: () => import('./features/profiles/profiles-page').then((m) => m.ProfilesPage),
  },
  {
    path: 'usage',
    title: 'Usage · skillcheck',
    loadComponent: () => import('./features/usage/usage-page').then((m) => m.UsagePage),
  },
  {
    path: 'insights',
    title: 'Insights report · skillcheck',
    loadComponent: () => import('./features/insights/insights-page').then((m) => m.InsightsPage),
  },
  {
    path: 'projects',
    title: 'Projects · skillcheck',
    loadComponent: () => import('./features/projects/projects-page').then((m) => m.ProjectsPage),
  },
  {
    path: 'plugins',
    title: 'Plugins · skillcheck',
    loadComponent: () => import('./features/plugins/plugins-page').then((m) => m.PluginsPage),
  },
  {
    path: 'servers',
    title: 'MCP servers · skillcheck',
    loadComponent: () => import('./features/servers/servers-page').then((m) => m.ServersPage),
  },
  {
    path: 'tools',
    title: 'Tools · skillcheck',
    loadComponent: () => import('./features/tools/tools-page').then((m) => m.ToolsPage),
  },
  {
    path: 'recipes',
    title: 'Tool recipes · skillcheck',
    loadComponent: () => import('./features/recipes/recipes-page').then((m) => m.RecipesPage),
  },
  {
    path: 'settings',
    title: 'Settings · skillcheck',
    loadComponent: () => import('./features/settings/settings-page').then((m) => m.SettingsPage),
  },
  { path: '**', redirectTo: 'overview' },
];
