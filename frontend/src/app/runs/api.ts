import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

export interface OptionInfo { option: number; title: string; required_inputs: string[]; commit_source: string; }
export interface RunCreate {
  option: number; form: string; tax_year?: number | null;
  reference_commit_id?: string | null; schema_zip_name?: string | null;
}
export interface ChangeRecord {
  id: string; option: number; form: string; tax_year: number | null;
  reference_commit_ids: string[]; schema_zip_name: string | null;
  playbook: string; status: string; created_at: string;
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
  runs(): Observable<ChangeRecord[]> { return this.http.get<ChangeRecord[]>(`${BASE}/runs`); }
}
