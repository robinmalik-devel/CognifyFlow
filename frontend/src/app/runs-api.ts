import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

// These mirror the response models in backend/app/api.py.
export type RunStatus = 'processing' | 'waiting_for_review' | 'approved' | 'rejected' | 'failed';

export interface RunSummary {
  id: string;
  file_name: string;
  status: RunStatus;
  created_at: string;
  updated_at: string;
}

export interface Discrepancy {
  field: string;
  reason: 'missing_in_document' | 'record_not_found' | 'mismatch' | 'not_pending';
  document_value: string | null;
  database_value: string | null;
}

export interface ReviewRequest {
  document_type: string;
  extracted_data: Record<string, string | null>;
  discrepancies: Discrepancy[];
  can_approve: boolean;
}

export interface RunDetail extends RunSummary {
  user_request: string;
  review_request: ReviewRequest | null;
  final_report: string | null;
}

export interface ReviewDecision {
  decision: 'approve' | 'reject';
  reason: string | null;
}

export interface Answer {
  conversation_id: string;
  answer: string;
  sources: string[];
}

export const STATUS_LABELS: Record<RunStatus, string> = {
  processing: 'Processing',
  waiting_for_review: 'Needs review',
  approved: 'Approved',
  rejected: 'Rejected',
  failed: 'Failed',
};

/** The only place that knows the API's URLs. */
@Injectable({ providedIn: 'root' })
export class RunsApi {
  private readonly http = inject(HttpClient);

  upload(file: File): Observable<RunSummary> {
    const form = new FormData();
    form.append('file', file);
    return this.http.post<RunSummary>('/api/runs', form);
  }

  list(): Observable<RunSummary[]> {
    return this.http.get<RunSummary[]>('/api/runs');
  }

  get(id: string): Observable<RunDetail> {
    return this.http.get<RunDetail>(this.url(id));
  }

  review(id: string, decision: ReviewDecision): Observable<RunDetail> {
    return this.http.post<RunDetail>(`${this.url(id)}/review`, decision);
  }

  continue(id: string): Observable<RunSummary> {
    return this.http.post<RunSummary>(`${this.url(id)}/continue`, null);
  }

  delete(id: string): Observable<void> {
    return this.http.delete<void>(this.url(id));
  }

  document(id: string): Observable<Blob> {
    return this.http.get(`${this.url(id)}/document`, { responseType: 'blob' });
  }

  ask(question: string, conversationId: string | null): Observable<Answer> {
    return this.http.post<Answer>('/api/questions', {
      question,
      conversation_id: conversationId,
    });
  }

  private url(id: string): string {
    return `/api/runs/${encodeURIComponent(id)}`;
  }
}

/** FastAPI sends "detail" as text, or as a list when the input was invalid. */
export function errorMessage(error: HttpErrorResponse): string {
  const detail = error.error?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg).join('; ');
  return 'The server could not be reached. Is the backend running?';
}
