import { HttpErrorResponse } from '@angular/common/http';
import { Component, DestroyRef, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { Answer, RunsApi, errorMessage } from './runs-api';

interface Exchange {
  question: string;
  answer: Answer | null; // null while waiting
}

@Component({
  selector: 'app-ask-page',
  imports: [FormsModule],
  templateUrl: './ask-page.html',
})
export class AskPage {
  private readonly api = inject(RunsApi);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly examples = [
    'When are ABC Technologies invoices due?',
    'Which invoices are still pending, and what do they add up to?',
    'What should I do if an invoice is higher than our records?',
  ];
  protected readonly exchanges = signal<Exchange[]>([]);
  protected readonly question = signal('');
  protected readonly waiting = signal(false);
  protected readonly error = signal('');

  // Sent with each follow-up, so the backend can load the earlier messages.
  private conversationId: string | null = null;

  protected ask(question: string): void {
    question = question.trim();
    if (!question || this.waiting()) return;
    this.waiting.set(true);
    this.error.set('');
    this.question.set('');
    this.exchanges.update((all) => [...all, { question, answer: null }]);

    this.api
      .ask(question, this.conversationId)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (answer) => {
          this.conversationId = answer.conversation_id;
          this.exchanges.update((all) => [...all.slice(0, -1), { question, answer }]);
          this.waiting.set(false);
        },
        error: (error: HttpErrorResponse) => {
          this.exchanges.update((all) => all.slice(0, -1));
          this.question.set(question); // so it can be sent again
          this.error.set(errorMessage(error));
          this.waiting.set(false);
        },
      });
  }

  protected startOver(): void {
    this.conversationId = null;
    this.exchanges.set([]);
    this.error.set('');
  }
}
