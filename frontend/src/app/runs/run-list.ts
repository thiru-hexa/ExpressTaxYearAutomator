import { Component, inject, signal } from '@angular/core';
import { Api, ChangeRecord } from './api';

@Component({
  selector: 'app-run-list',
  template: `
    <h2>Runs</h2>
    <table>
      <tr><th>ID</th><th>Form</th><th>Playbook</th><th>Tax year</th><th>Commits</th><th>Status</th></tr>
      @for (r of runs(); track r.id) {
        <tr><td>{{ r.id }}</td><td>{{ r.form }}</td><td>{{ r.playbook }}</td><td>{{ r.tax_year ?? '-' }}</td>
        <td>{{ r.reference_commit_ids.join(', ') || '-' }}</td><td>{{ r.status }}</td></tr>
      }
    </table>
  `,
  styles: `table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccc;padding:.4rem;text-align:left}`,
})
export class RunList {
  runs = signal<ChangeRecord[]>([]);
  constructor() { inject(Api).runs().subscribe((r) => this.runs.set(r)); }
}
