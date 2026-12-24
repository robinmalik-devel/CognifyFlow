import { Routes } from '@angular/router';
import { AskPage } from './ask-page';
import { RunListPage } from './run-list-page';
import { RunPage } from './run-page';

export const routes: Routes = [
  { path: '', component: RunListPage },
  { path: 'ask', component: AskPage },
  { path: 'runs/:id', component: RunPage },
  { path: '**', redirectTo: '' },
];
