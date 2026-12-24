import { Component, inject } from '@angular/core';
import { RouterLink, RouterOutlet } from '@angular/router';
import { Auth } from './auth';

@Component({
  selector: 'app-root',
  imports: [RouterLink, RouterOutlet],
  template: `
    <header>
      <a routerLink="/">Invoice review</a>
      <a routerLink="/ask">Ask</a>
      <span>{{ auth.userName }}</span>
      <button type="button" (click)="auth.signOut()">Sign out</button>
    </header>
    <main><router-outlet /></main>
  `,
})
export class App {
  protected readonly auth = inject(Auth);
}
