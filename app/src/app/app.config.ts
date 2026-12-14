import { ApplicationConfig, provideBrowserGlobalErrorListeners } from '@angular/core';
import { provideRouter, withComponentInputBinding, withHashLocation } from '@angular/router';
import { routes } from './app.routes';

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    // Hash URLs: the desktop shell serves static files, so deep links must not depend on server rewrites.
    provideRouter(routes, withComponentInputBinding(), withHashLocation()),
  ],
};
