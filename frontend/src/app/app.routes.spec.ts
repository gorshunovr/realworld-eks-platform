import '@angular/compiler';
import { describe, it, expect } from 'vitest';
import { routes } from './app.routes';

describe('app routes', () => {
  it('ends with the catch-all route', () => {
    expect(routes[routes.length - 1].path).toBe('**');
  });
});
