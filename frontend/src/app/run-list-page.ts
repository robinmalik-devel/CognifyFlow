import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Router, RouterLink } from '@angular/router';
import { EMPTY, catchError, exhaustMap, timer } from 'rxjs';
import { RunSummary, RunsApi, STATUS_LABELS, errorMessage } from './runs-api';

const REFRESH_MS = 3000;

@Component({
  selector: 'app-run-list-page',
  imports: [DatePipe, RouterLink],
  templateUrl: './run-list-page.html',
})
export class RunListPage {
  private readonly api = inject(RunsApi);
  private readonly router = inject(Router);

  protected readonly labels = STATUS_LABELS;
  protected readonly runs = signal<RunSummary[] | null>(null);
  protected readonly loadError = signal('');
  protected readonly uploadError = signal('');
  protected readonly uploading = signal(false);

  constructor() {
    timer(0, REFRESH_MS)
      .pipe(
        // exhaustMap: if a response is slow, skip a turn instead of piling up.
        exhaustMap(() =>
          this.api.list().pipe(
            // Caught inside, so one failed refresh does not stop the timer.
            catchError((error: HttpErrorResponse) => {
              this.loadError.set(errorMessage(error));
              return EMPTY;
            }),
          ),
        ),
        takeUntilDestroyed(), // stop when the user leaves the page
      )
      .subscribe((runs) => {
        this.runs.set(runs);
        this.loadError.set('');
      });
  }

  protected upload(input: HTMLInputElement): void {
    const file = input.files?.[0];
    if (!file) return;
    this.uploading.set(true);
    this.uploadError.set('');
    this.api.upload(file).subscribe({
      next: (run) => this.router.navigate(['/runs', run.id]),
      error: (error: HttpErrorResponse) => {
        this.uploadError.set(errorMessage(error));
        this.uploading.set(false);
        input.value = ''; // so choosing the same file again is noticed
      },
    });
  }
}
