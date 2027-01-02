import { describe, it, expect, beforeEach, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ReactNode } from 'react';
import { useInfiniteLogs } from '../useInfiniteLogs';
import { authenticatedFetch } from '../../lib/api';

const auth = vi.hoisted(() => ({
  isAuthenticated: false,
  isLoading: false,
  getAccessTokenSilently: vi.fn(),
}));

vi.mock('@auth0/auth0-react', () => ({
  useAuth0: () => auth,
}));

vi.mock('../../lib/api', () => ({
  authenticatedFetch: vi.fn(),
}));

const mockFetch = vi.fn();
globalThis.fetch = mockFetch;

vi.stubEnv('VITE_API_BASE', 'http://localhost:8000');

const emptyPage = {
  items: [],
  total: 0,
  pagination: { total: 0, limit: 20, offset: 0, has_more: false },
  links: { self: '/v1/logs', next: null, prev: null },
};

const okResponse = () => ({ ok: true, json: async () => emptyPage });

const createWrapper = () => {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
};

describe('useInfiniteLogs', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    auth.isAuthenticated = false;
    auth.isLoading = false;
    mockFetch.mockResolvedValue(okResponse());
    vi.mocked(authenticatedFetch).mockResolvedValue(okResponse() as unknown as Response);
  });

  it('sends the token with a found filter when signed in', async () => {
    auth.isAuthenticated = true;
    const { result } = renderHook(() => useInfiniteLogs({ showLogged: false }), {
      wrapper: createWrapper(),
    });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(authenticatedFetch).toHaveBeenCalledTimes(1);
    expect(vi.mocked(authenticatedFetch).mock.calls[0][0]).toContain('exclude_found=true');
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it('sends the token with the only-found filter when signed in', async () => {
    auth.isAuthenticated = true;
    const { result } = renderHook(() => useInfiniteLogs({ showNotLogged: false }), {
      wrapper: createWrapper(),
    });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(vi.mocked(authenticatedFetch).mock.calls[0][0]).toContain('only_found=true');
    expect(mockFetch).not.toHaveBeenCalled();
  });

  it('stays anonymous without a found filter, so the API cache is shared', async () => {
    auth.isAuthenticated = true;
    const { result } = renderHook(() => useInfiniteLogs({ userId: 5 }), {
      wrapper: createWrapper(),
    });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockFetch).toHaveBeenCalledTimes(1);
    expect(authenticatedFetch).not.toHaveBeenCalled();
  });

  it('waits for Auth0 before a found filter request', async () => {
    auth.isAuthenticated = false;
    auth.isLoading = true;
    const { result } = renderHook(() => useInfiniteLogs({ showLogged: false }), {
      wrapper: createWrapper(),
    });

    // Give any stray request a chance to go out
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(result.current.fetchStatus).toBe('idle');
    expect(mockFetch).not.toHaveBeenCalled();
    expect(authenticatedFetch).not.toHaveBeenCalled();
  });

  it('only asks for the total with the first page', async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        ...emptyPage,
        pagination: { total: 50, limit: 20, offset: 0, has_more: true },
      }),
    });
    const { result } = renderHook(() => useInfiniteLogs(), { wrapper: createWrapper() });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    await act(async () => {
      await result.current.fetchNextPage();
    });

    const urls = mockFetch.mock.calls.map(([url]) => new URL(url as string).searchParams);
    expect(urls[0].get('include_total')).toBeNull();
    expect(urls[1].get('skip')).toBe('20');
    expect(urls[1].get('include_total')).toBe('false');
  });
});
