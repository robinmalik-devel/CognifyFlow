import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { expect, it } from 'vitest';
import { Auth, authInterceptor } from './auth';

it('sends the token to our API and nowhere else', async () => {
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([authInterceptor])),
      provideHttpClientTesting(),
      { provide: Auth, useValue: { getToken: () => Promise.resolve('secret') } },
    ],
  });
  const client = TestBed.inject(HttpClient);
  const http = TestBed.inject(HttpTestingController);
  client.get('/api/runs').subscribe();
  client.get('https://example.com/api/').subscribe();
  await Promise.resolve(); // getToken is asynchronous

  const ours = http.expectOne('/api/runs').request;
  const theirs = http.expectOne('https://example.com/api/').request;
  expect(ours.headers.get('Authorization')).toBe('Bearer secret');
  expect(theirs.headers.has('Authorization')).toBe(false);
});
