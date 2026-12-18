import { Component, inject, OnDestroy, signal } from '@angular/core';
import { Api, ChangeRecord } from './api';

@Component({
  selector: 'app-run-list',
  template: `
    <h2>Runs</h2>
    @if (error()) { <p class="err">{{ error() }}</p> }
    <table>
      <tr><th>ID</th><th>Form</th><th>Playbook</th><th>Tax year</th><th>Commits</th><th>Status</th><th></th></tr>
      @for (r of runs(); track r.id) {
        <tr>
          <td><a href="javascript:void 0" (click)="toggle(r.id)">{{ r.id }}</a></td>
          <td>{{ r.form }}</td><td>{{ r.playbook }}</td><td>{{ r.tax_year ?? '-' }}</td>
          <td>{{ r.reference_commit_ids.join(', ') || '-' }}</td>
          <td><span class="st {{ r.status }}">{{ r.status }}</span></td>
          <td><button [disabled]="r.status === 'running'" (click)="start(r)">{{ r.steps.length ? 'Re-run' : 'Run' }}</button></td>
        </tr>
        @if (open() === r.id) {
          <tr><td colspan="7" class="detail">
            <p class="meta">Executor: {{ r.executor ?? '-' }} · Branch: {{ r.branch ?? '-' }}
              @if (r.pr_description_file) { · PR description: {{ r.pr_description_file }} }</p>
            @if (r.pr_url) { <p><b>Pull request:</b> <a [href]="r.pr_url" target="_blank">{{ r.pr_url }}</a></p> }
            @else if (r.status === 'in_review') { <p><button (click)="openPr(r)">Create pull request</button></p> }
            @for (n of r.notes; track n) { <p class="err">{{ n }}</p> }
            <ol>
              @for (s of r.steps; track s.id) {
                <li><span class="st {{ s.status }}">{{ s.status }}</span> <b>{{ s.id }}</b> {{ s.title }}
                  @if (s.commit) { <code>{{ s.commit }}</code> ({{ s.changed_files.length }} files) }
                  @if (s.output && s.status !== 'done' && s.status !== 'pending') { <pre>{{ s.output }}</pre> }
                </li>
              }
            </ol>
            @for (c of r.checks; track c.command) { <p>{{ c.ok ? 'PASS' : 'FAIL' }} <code>{{ c.command }}</code></p> }
            @if (r.human_steps.length) {
              <b>Needs a person</b><ul>@for (h of r.human_steps; track h) { <li>{{ h }}</li> }</ul>
            }
          </td></tr>
        }
      }
    </table>
  `,
  styles: `table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccc;padding:.4rem;text-align:left}
    .detail{background:#f7f9fc;font-size:.9rem}.meta{color:#555}.err{color:#b00020}pre{white-space:pre-wrap;max-height:10rem;overflow:auto;background:#fff;padding:.4rem;border:1px solid #ddd}
    .st{padding:0 .4rem;border-radius:3px;background:#e8e8e8;font-size:.78rem}
    .st.done,.st.in_review{background:#d7f0dc}.st.running{background:#fff1c2}
    .st.failed,.st.stopped{background:#f8d4d4}.st.skipped{background:#eee;color:#777}`,
})
export class RunList implements OnDestroy {
  private api = inject(Api);
  runs = signal<ChangeRecord[]>([]);
  open = signal('');
  error = signal('');
  private timer = setInterval(() => this.refresh(), 2000);

  constructor() { this.refresh(); }
  ngOnDestroy() { clearInterval(this.timer); }
  refresh() { this.api.runs().subscribe((r) => this.runs.set(r)); }
  toggle(id: string) { this.open.set(this.open() === id ? '' : id); }

  openPr(r: ChangeRecord) {
    this.error.set('');
    this.api.openPr(r.id).subscribe({
      next: () => this.refresh(),
      error: (e) => this.error.set(e.error?.detail ?? 'Could not create the pull request'),
    });
  }

  start(r: ChangeRecord) {
    this.error.set('');
    this.open.set(r.id);
    this.api.execute(r.id).subscribe({
      next: () => this.refresh(),
      error: (e) => this.error.set(e.error?.detail ?? 'Could not start the run'),
    });
  }
}
