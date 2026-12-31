import { ChangeDetectionStrategy, Component } from '@angular/core';
import { RouterLink } from '@angular/router';

@Component({
  selector: 'app-not-found-page',
  template: `
    <div class="container page">
      <h1>Page not found</h1>
      <p><a routerLink="/">Go to the home page</a></p>
    </div>
  `,
  imports: [RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export default class NotFoundComponent {}
