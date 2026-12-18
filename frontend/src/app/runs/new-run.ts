import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { Api, OptionInfo } from './api';

@Component({
  selector: 'app-new-run',
  imports: [FormsModule],
  template: `
    <h2>Start a run</h2>
    <label>Option
      <select [ngModel]="option()" (ngModelChange)="option.set(+$event)">
        @for (o of options(); track o.option) { <option [value]="o.option">{{ o.option }}. {{ o.title }}</option> }
      </select>
    </label>
    <label>Form
      <select [(ngModel)]="form"><option>2290</option><option>8849</option><option>2290A</option></select>
    </label>
    @if (needs('tax_year')) { <label>{{ option() === 1 ? 'Current tax year (the year the new version belongs to)' : 'Tax year' }} <input type="number" [(ngModel)]="taxYear" /></label> }
    @if (needs('reference_commit_id')) { <label>Reference commit ID <input [(ngModel)]="commit" /></label> }
    @if (needs('schema_zip_name')) { <label>Schema &amp; business rule ZIP <input type="file" (change)="onZip($any($event.target).files?.[0])" /></label> }
    @if (needs('schema_version')) { <label>Schema version <input [(ngModel)]="schemaVersion" placeholder="e.g. 1.0 or V1_0" /></label> }
    @if (needs('project_location')) {
      <label>Project location (folder)
        <input [(ngModel)]="location" placeholder="C:\\Projects\\ExpressTruckTax" />
      </label>
      <p class="hint">If the folder is empty or missing, the code is cloned from GitHub (develop) and a work branch is created, then the project opens in VS Code. Every change is built.</p>
    }
    @if (option() === 3) { <p class="hint">Commit IDs are pulled from the registry.</p> }
    <button (click)="submit()">Start run</button>
    @if (error()) { <p class="err">{{ error() }}</p> }
  `,
  styles: `label{display:block;margin:.8rem 0}select,input{display:block;margin-top:.25rem;padding:.35rem;min-width:320px}
    .err{color:#b00020}.hint{color:#555}button{padding:.5rem 1.2rem}`,
})
export class NewRun {
  private api = inject(Api);
  private router = inject(Router);
  options = signal<OptionInfo[]>([]);
  option = signal(1);
  form = '2290';
  taxYear: number | null = null;
  commit = '';
  zip = '';
  schemaVersion = '';
  location = '';
  zipFile: File | null = null;
  error = signal('');

  constructor() { this.api.options().subscribe((o) => this.options.set(o)); }

  needs(field: string) { return this.options().find((o) => o.option === this.option())?.required_inputs.includes(field) ?? false; }

  onZip(f?: File) { this.zipFile = f ?? null; this.zip = f?.name ?? ''; }

  submit() {
    if (this.zipFile && this.needs('schema_zip_name')) {
      this.api.upload(this.zipFile).subscribe({
        next: (u) => { this.zip = u.name; this.create(); },
        error: (e) => this.error.set(e.error?.detail ?? 'Upload failed'),
      });
    } else { this.create(); }
  }

  private create() {
    this.error.set('');
    this.api.createRun({
      option: this.option(), form: this.form, tax_year: this.taxYear,
      reference_commit_id: this.commit || null, schema_zip_name: this.zip || null,
      schema_version: this.schemaVersion || null, project_location: this.location || null,
    }).subscribe({
      next: () => this.router.navigateByUrl('/runs'),
      error: (e) => this.error.set(e.error?.detail ?? 'Request failed'),
    });
  }
}
