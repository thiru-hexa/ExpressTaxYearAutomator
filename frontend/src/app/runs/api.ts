import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export interface OptionInfo { option: number; title: string; required_inputs: string[]; commit_source: string; }
export interface RunCreate {
  option: number; form: string; tax_year?: number | null;
  reference_commit_id?: string | null; schema_zip_name?: string | null;
  schema_version?: string | null; project_location?: string | null;
}
export interface ChangeRecord {
  id: string; option: number; form: string; tax_year: number | null;
  reference_commit_ids: string[]; schema_zip_name: string | null;
  playbook: string; status: string; created_at: string;
  branch: string | null; executor: string | null; notes: string[];
  steps: { id: string; title: string; status: string; commit: string | null; changed_files: string[]; output: string }[];
  checks: { command: string; ok: boolean; output: string }[];
  human_steps: string[]; pr_description_file: string | null; pr_url: string | null;
}

export interface PlaybookStep { id: string; area?: string; title: string; detail: string; applies_to?: string[]; }
export interface Playbook {
  name: string; version: number; inputs: string[]; reference_commit: string;
  includes_playbook?: string; excluded?: string[]; allowed_files: string[];
  steps: PlaybookStep[]; human_steps: string[]; checks: string[];
  db_script?: { database: string; run_when?: string; note?: string; statements: string[] };
}

const BASE = 'http://localhost:8000/api';

@Injectable({ providedIn: 'root' })
export class Api {
  private http = inject(HttpClient);
  options(): Observable<OptionInfo[]> { return this.http.get<OptionInfo[]>(`${BASE}/options`); }
  createRun(r: RunCreate): Observable<ChangeRecord> { return this.http.post<ChangeRecord>(`${BASE}/runs`, r); }
  playbook(option: number): Observable<Playbook> { return this.http.get<Playbook>(`${BASE}/playbooks/${option}`); }
  execute(id: string, executor?: string): Observable<ChangeRecord> {
    return this.http.post<ChangeRecord>(`${BASE}/runs/${id}/execute`, null, { params: executor ? { executor } : {} });
  }
  openPr(id: string): Observable<ChangeRecord> { return this.http.post<ChangeRecord>(`${BASE}/runs/${id}/pull-request`, null); }
  run(id: string): Observable<ChangeRecord> { return this.http.get<ChangeRecord>(`${BASE}/runs/${id}`); }
  upload(file: File): Observable<{ name: string }> {
    const f = new FormData(); f.append('file', file);
    return this.http.post<{ name: string }>(`${BASE}/uploads`, f);
  }
  runs(): Observable<ChangeRecord[]> { return this.http.get<ChangeRecord[]>(`${BASE}/runs`); }
}
