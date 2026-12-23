import '@angular/compiler';
import { describe, it, expect } from 'vitest';
import { routes } from './app.routes';

describe('routes', () => {
  it('ends with the catch-all route', () => {
    expect(routes.at(-1)?.path).toBe('**');
  });
});
