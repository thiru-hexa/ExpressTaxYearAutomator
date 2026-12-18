import { Routes } from '@angular/router';
import { NewRun } from './runs/new-run';
import { Playbooks } from './runs/playbooks';
import { RunList } from './runs/run-list';

export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'runs/new' },
  { path: 'runs/new', component: NewRun },
  { path: 'runs', component: RunList },
  { path: 'playbooks', component: Playbooks },
];
