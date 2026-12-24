import { KeyValuePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, DestroyRef, OnInit, computed, inject, input, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { DomSanitizer, SafeResourceUrl } from '@angular/platform-browser';
import { Router } from '@angular/router';
import { exhaustMap, takeWhile, timer } from 'rxjs';
import { Auth } from './auth';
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
  private readonly router = inject(Router);
  protected readonly auth = inject(Auth);

  readonly id = input.required<string>();

  protected readonly labels = STATUS_LABELS;
  protected readonly problems = PROBLEMS;
  protected readonly run = signal<RunDetail | null>(null);
  protected readonly error = signal('');
  protected readonly submitting = signal(false);
  protected readonly reason = signal('');

  protected readonly documentUrl = signal<SafeResourceUrl | null>(null);

  // These only guide the user. The backend enforces the same rules.
  protected readonly canReject = computed(() => !this.submitting() && this.auth.isReviewer);
  protected readonly canApprove = computed(
    () => this.canReject() && !!this.reason().trim() && !!this.run()?.review_request?.can_approve,
  );

  ngOnInit(): void {
    this.watch();
    this.loadDocument();
  }

  protected review(decision: 'approve' | 'reject'): void {
    this.submitting.set(true);
    this.error.set('');
    const answer = {
      decision,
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

  protected delete(run: RunDetail): void {
    const message =
      `Delete "${run.file_name}"? This cannot be undone.` +
      (run.status === 'approved' ? ' The invoice stays approved.' : '');
    if (!window.confirm(message)) return;
    this.submitting.set(true);
    this.error.set('');
    this.api.delete(run.id).subscribe({
      next: () => this.router.navigate(['/']),
      error: (error: HttpErrorResponse) => {
        this.error.set(errorMessage(error));
        this.submitting.set(false);
        this.watch();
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

  /**
   * An iframe cannot send our sign-in token, so we download the file ourselves
   * and give the iframe a temporary address that only this page can use.
   */
  private loadDocument(): void {
    this.api
      .document(this.id())
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (file) => {
          const url = URL.createObjectURL(file);
          this.destroyRef.onDestroy(() => URL.revokeObjectURL(url)); // free the memory
          // Angular blocks iframe addresses by default. This one is safe: we made
          // it, and the backend only ever serves PDF or plain text. The part after
          // "#" hides the PDF viewer's thumbnails and fits the page width.
          this.documentUrl.set(
            this.sanitizer.bypassSecurityTrustResourceUrl(`${url}#navpanes=0&view=FitH`),
          );
        },
        error: () => this.error.set('The original document could not be loaded.'),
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
