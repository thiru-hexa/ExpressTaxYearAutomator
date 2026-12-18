import { Component, inject, signal } from '@angular/core';
import { Api, Playbook } from './api';

const TABS = [
  { option: 1, label: '1. Schema & business rules' },
  { option: 2, label: '2. Prefile' },
  { option: 3, label: '3. Tax year' },
];

@Component({
  selector: 'app-playbooks',
  template: `
    <h2>Playbooks</h2>
    <div class="tabs">
      @for (t of tabs; track t.option) {
        <button [class.on]="t.option === current()" (click)="load(t.option)">{{ t.label }}</button>
      }
    </div>
    @if (pb(); as p) {
      <p class="meta"><b>{{ p.name }}</b> v{{ p.version }} · reference commit: {{ p.reference_commit }}
        @if (p.includes_playbook) { · includes <i>{{ p.includes_playbook }}</i> }</p>
      <p class="meta">Inputs: {{ p.inputs.join(', ') }}
        @if (p.excluded?.length) { · Excluded: {{ p.excluded!.join(', ') }} }</p>

      <h3>Steps ({{ p.steps.length }})</h3>
      <ol>
        @for (s of p.steps; track s.id) {
          <li><b>{{ s.title }}</b> @if (s.area) { <span class="tag">{{ s.area }}</span> }
            @if (s.applies_to) { <span class="tag">{{ s.applies_to.join(', ') }} only</span> }
            <div class="d">{{ s.detail }}</div></li>
        }
      </ol>

      @if (p.db_script; as db) {
        <h3>Database script (draft only, never auto-run)</h3>
        <p class="meta">{{ db.database }}@if (db.run_when) { · run: {{ db.run_when }} }</p>
        <ul>@for (q of db.statements; track q) { <li class="d">{{ q }}</li> }</ul>
        @if (db.note) { <p class="meta">{{ db.note }}</p> }
      }

      <h3>Human-only steps ({{ p.human_steps.length }})</h3>
      <ul>@for (h of p.human_steps; track h) { <li>{{ h }}</li> }</ul>

      <h3>Allowed files ({{ p.allowed_files.length }})</h3>
      <ul class="files">@for (f of p.allowed_files; track f) { <li><code>{{ f }}</code></li> }</ul>

      <h3>Checks</h3>
      <ul>@for (c of p.checks; track c) { <li>{{ c }}</li> }</ul>
    } @else if (error()) { <p class="err">{{ error() }}</p> }
  `,
  styles: `
    .tabs button{padding:.45rem .9rem;margin-right:.4rem;border:1px solid #12355b;background:#fff;color:#12355b;cursor:pointer}
    .tabs button.on{background:#12355b;color:#fff}
    .meta{color:#444;font-size:.9rem;margin:.4rem 0}
    .tag{background:#e3edf8;color:#12355b;border-radius:3px;padding:0 .4rem;font-size:.75rem;margin-left:.3rem}
    .d{color:#444;font-size:.9rem;margin:.15rem 0 .6rem}
    .files{columns:1;font-size:.85rem}.err{color:#b00020}
    h3{margin-top:1.4rem;border-bottom:1px solid #ddd;padding-bottom:.2rem}`,
})
export class Playbooks {
  private api = inject(Api);
  tabs = TABS;
  current = signal(1);
  pb = signal<Playbook | null>(null);
  error = signal('');

  constructor() { this.load(1); }

  load(option: number) {
    this.current.set(option);
    this.error.set('');
    this.api.playbook(option).subscribe({
      next: (p) => this.pb.set(p),
      error: () => { this.pb.set(null); this.error.set('Could not load playbook (is the backend running?)'); },
    });
  }
}
