import { KeyValuePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, DestroyRef, OnInit, computed, inject, input, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { DomSanitizer } from '@angular/platform-browser';
import { exhaustMap, takeWhile, timer } from 'rxjs';
import { Discrepancy, RunDetail, RunsApi, STATUS_LABELS, errorMessage } from './runs-api';

const REFRESH_MS = 1500;

const PROBLEMS: Record<Discrepancy['reason'], string> = {
  mismatch: 'Does not match our records',
  missing_in_document: 'Could not be read from the document',
  record_not_found: 'No such invoice in our records',
  not_pending: 'Already processed',
};

@Component({
  selector: 'app-run-page',
  imports: [FormsModule, KeyValuePipe],
  templateUrl: './run-page.html',
})
export class RunPage implements OnInit {
  private readonly api = inject(RunsApi);
  private readonly sanitizer = inject(DomSanitizer);
  private readonly destroyRef = inject(DestroyRef);

  readonly id = input.required<string>();

  protected readonly labels = STATUS_LABELS;
  protected readonly problems = PROBLEMS;
  protected readonly run = signal<RunDetail | null>(null);
  protected readonly error = signal('');
  protected readonly submitting = signal(false);
  protected readonly reviewer = signal('');
  protected readonly reason = signal('');

  // Angular blocks iframe URLs by default. This one is safe to allow: it always
  // points at our own API, and the ID is escaped.
  protected readonly documentUrl = computed(() =>
    this.sanitizer.bypassSecurityTrustResourceUrl(
      // Tells the PDF viewer to hide its thumbnails and fit the page width.
      `${this.api.documentUrl(this.id())}#navpanes=0&view=FitH`,
    ),
  );

  // These only guide the user. The backend enforces the same rules.
  protected readonly canReject = computed(() => !this.submitting() && !!this.reviewer().trim());
  protected readonly canApprove = computed(
    () => this.canReject() && !!this.reason().trim() && !!this.run()?.review_request?.can_approve,
  );

  ngOnInit(): void {
    this.watch();
  }

  protected review(decision: 'approve' | 'reject'): void {
    this.submitting.set(true);
    this.error.set('');
    const answer = {
      decision,
      reviewer: this.reviewer().trim(),
      reason: this.reason().trim() || null,
    };
    this.api.review(this.id(), answer).subscribe({
      next: (run) => {
        this.run.set(run);
        this.submitting.set(false);
        if (run.status === 'waiting_for_review') {
          this.error.set('Our records changed during your review. Please check the new findings.');
        }
      },
      error: (error: HttpErrorResponse) => {
        this.error.set(errorMessage(error));
        this.submitting.set(false);
        this.watch(); // someone else may have reviewed it: show the current state
      },
    });
  }

  protected tryAgain(): void {
    this.submitting.set(true);
    this.error.set('');
    this.api.continue(this.id()).subscribe({
      next: () => {
        this.submitting.set(false);
        this.watch();
      },
      error: (error: HttpErrorResponse) => {
        this.error.set(errorMessage(error));
        this.submitting.set(false);
        this.watch();
      },
    });
  }

  /** Load the run, and keep refreshing only while it is being processed. */
  private watch(): void {
    timer(0, REFRESH_MS)
      .pipe(
        exhaustMap(() => this.api.get(this.id())),
        takeWhile((run) => run.status === 'processing', true),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (run) => this.run.set(run),
        error: (error: HttpErrorResponse) => this.error.set(errorMessage(error)),
      });
  }
}
