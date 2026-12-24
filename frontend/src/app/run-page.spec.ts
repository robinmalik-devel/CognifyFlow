import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Router } from '@angular/router';
import { Auth } from './auth';
import { RunPage } from './run-page';
import { RunDetail } from './runs-api';

const WAITING: RunDetail = {
  id: 'run-1',
  file_name: 'invoice.pdf',
  status: 'waiting_for_review',
  created_at: '2026-12-24T08:00:00Z',
  updated_at: '2026-12-24T08:00:00Z',
  user_request: 'Verify',
  final_report: null,
  review_request: {
    document_type: 'invoice',
    extracted_data: { amount: '50000.00' },
    discrepancies: [
      {
        field: 'amount',
        reason: 'mismatch',
        document_value: '50000.00',
        database_value: '45000.00',
      },
    ],
    can_approve: true,
  },
};

describe('RunPage', () => {
  let fixture: ComponentFixture<RunPage>;
  let http: HttpTestingController;
  const auth = { isReviewer: true };

  beforeEach(() => {
    vi.useFakeTimers();
    auth.isReviewer = true;
    // These do not work in the simulated browser used for tests.
    URL.createObjectURL = () => 'blob:test';
    URL.revokeObjectURL = () => {};
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: Auth, useValue: auth },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(RunPage);
    fixture.componentRef.setInput('id', 'run-1');
    fixture.detectChanges();
    http.expectOne('/api/runs/run-1/document').flush(new Blob(['text']));
  });

  afterEach(() => {
    http.verify();
    vi.useRealTimers();
  });

  /** Answer the next GET of the run. */
  function load(run: RunDetail, afterMs = 0): void {
    vi.advanceTimersByTime(afterMs);
    http.expectOne('/api/runs/run-1').flush(run);
    fixture.detectChanges();
  }

  async function type(selector: string, text: string): Promise<void> {
    // ngModel connects to its field just after rendering, so let that happen.
    await vi.advanceTimersByTimeAsync(0);
    const field = fixture.nativeElement.querySelector(selector);
    field.value = text;
    field.dispatchEvent(new Event('input'));
    fixture.detectChanges();
  }

  function button(label: string): HTMLButtonElement {
    const buttons: HTMLButtonElement[] = [...fixture.nativeElement.querySelectorAll('button')];
    return buttons.find((item) => item.textContent?.trim() === label)!;
  }

  it('refreshes while processing and stops once a person is needed', () => {
    load({ ...WAITING, status: 'processing', review_request: null });
    load(WAITING, 1500);
    vi.advanceTimersByTime(10_000);
    http.expectNone('/api/runs/run-1');
    expect(fixture.nativeElement.textContent).toContain('45000.00');
  });

  it('needs a reason to approve, but not to reject', async () => {
    load(WAITING);
    expect(button('Reject').disabled).toBe(false);
    expect(button('Approve').disabled).toBe(true);

    await type('textarea', 'Checked');
    expect(button('Approve').disabled).toBe(false);
  });

  it('lets people without the Reviewer role look but not decide', async () => {
    auth.isReviewer = false;
    load(WAITING);
    await type('textarea', 'Checked');
    expect(button('Approve').disabled).toBe(true);
    expect(button('Reject').disabled).toBe(true);
    expect(fixture.nativeElement.textContent).toContain('need the Reviewer role');
    expect(button('Delete')).toBeUndefined();
  });

  it('deletes only after confirmation, then returns to the list', () => {
    load(WAITING);
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Delete').click();
    http.expectNone('/api/runs/run-1');

    confirm.mockReturnValue(true);
    button('Delete').click();
    const request = http.expectOne('/api/runs/run-1');
    expect(request.request.method).toBe('DELETE');
    request.flush(null);
    expect(navigate).toHaveBeenCalledWith(['/']);
  });

  it('never enables Approve when the backend says it cannot be approved', async () => {
    load({ ...WAITING, review_request: { ...WAITING.review_request!, can_approve: false } });
    await type('textarea', 'Please');
    expect(button('Approve').disabled).toBe(true);
    expect(button('Reject').disabled).toBe(false);
  });

  it('shows the current state when someone else reviewed it first', async () => {
    load(WAITING);
    button('Reject').click();
    http
      .expectOne('/api/runs/run-1/review')
      .flush({ detail: 'This run is not waiting for a review.' }, { status: 409, statusText: '' });
    load({ ...WAITING, status: 'approved', review_request: null, final_report: 'By Ravi' });

    expect(fixture.nativeElement.textContent).toContain('not waiting for a review');
    expect(fixture.nativeElement.textContent).toContain('By Ravi');
  });
});
