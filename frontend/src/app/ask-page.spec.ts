import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { beforeEach, describe, expect, it } from 'vitest';
import { AskPage } from './ask-page';

describe('AskPage', () => {
  let fixture: ComponentFixture<AskPage>;
  let http: HttpTestingController;

  beforeEach(async () => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(AskPage);
    await fixture.whenStable();
  });

  async function ask(question: string) {
    const input: HTMLInputElement = fixture.nativeElement.querySelector('input');
    input.value = question;
    input.dispatchEvent(new Event('input'));
    await fixture.whenStable();
    fixture.nativeElement.querySelector('button[type=submit]').click();
    return http.expectOne('/api/questions');
  }

  it('sends the conversation ID with follow-up questions', async () => {
    const first = await ask('When is it due?');
    expect(first.request.body).toEqual({ question: 'When is it due?', conversation_id: null });
    first.flush({ conversation_id: 'c1', answer: 'In 45 days.', sources: ['contract.md'] });
    await fixture.whenStable();
    expect(fixture.nativeElement.textContent).toContain('In 45 days.');
    expect(fixture.nativeElement.textContent).toContain('Looked at: contract.md');

    const second = await ask('And if we are late?');
    expect(second.request.body.conversation_id).toBe('c1');
  });

  it('keeps the question when it fails, so it can be sent again', async () => {
    const request = await ask('When is it due?');
    request.flush({ detail: 'Please try again.' }, { status: 502, statusText: '' });
    await fixture.whenStable();
    expect(fixture.nativeElement.querySelector('input').value).toBe('When is it due?');
    expect(fixture.nativeElement.textContent).toContain('Please try again.');
  });
});
