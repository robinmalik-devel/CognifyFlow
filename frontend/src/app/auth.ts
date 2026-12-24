import { HttpInterceptorFn } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import {
  AccountInfo,
  CacheLookupPolicy,
  InteractionRequiredAuthError,
  PublicClientApplication,
} from '@azure/msal-browser';
import { from, switchMap } from 'rxjs';

// Identifiers, not secrets: every visitor's browser needs them to sign in.
const TENANT_ID = '2a4a942d-d175-4db8-835c-dda2d358465f';
const CLIENT_ID = '5c3175fa-2dc4-46dd-b257-1e08a932523c';
const SCOPES = [`api://${CLIENT_ID}/access_as_user`];

@Injectable({ providedIn: 'root' })
export class Auth {
  private readonly msal = new PublicClientApplication({
    auth: {
      clientId: CLIENT_ID,
      authority: `https://login.microsoftonline.com/${TENANT_ID}`,
      redirectUri: window.location.origin,
    },
    // Cleared when the tab closes, unlike localStorage.
    cache: { cacheLocation: 'sessionStorage' },
  });
  private account!: AccountInfo;

  /** Runs before the app starts, so every page can rely on a signed-in user. */
  async signIn(): Promise<void> {
    await this.msal.initialize();
    // Not null when Microsoft has just sent the user back to us.
    const result = await this.msal.handleRedirectPromise();
    const account = result?.account ?? this.msal.getAllAccounts()[0];
    if (!account) {
      await this.msal.loginRedirect({ scopes: SCOPES });
      return new Promise(() => {}); // the browser is leaving this page
    }
    this.account = account;
  }

  get userName(): string {
    return this.account.name || this.account.username;
  }

  /** Only decides what to show. The backend checks the role itself. */
  get isReviewer(): boolean {
    return this.account.idTokenClaims?.roles?.includes('Invoice.Review') ?? false;
  }

  /** Tokens last about an hour; this renews them when needed. */
  async getToken(): Promise<string> {
    try {
      const result = await this.msal.acquireTokenSilent({
        account: this.account,
        scopes: SCOPES,
        cacheLookupPolicy: CacheLookupPolicy.AccessTokenAndRefreshToken,
      });
      return result.accessToken;
    } catch (error) {
      if (!(error instanceof InteractionRequiredAuthError)) throw error;
      await this.msal.acquireTokenRedirect({ account: this.account, scopes: SCOPES });
      return new Promise(() => {});
    }
  }

  signOut(): void {
    void this.msal.logoutRedirect({ account: this.account });
  }
}

/** Adds the token to our own API calls, and never to any other address. */
export const authInterceptor: HttpInterceptorFn = (request, next) => {
  if (!request.url.startsWith('/api/')) return next(request);
  return from(inject(Auth).getToken()).pipe(
    switchMap((token) => next(request.clone({ setHeaders: { Authorization: `Bearer ${token}` } }))),
  );
};
