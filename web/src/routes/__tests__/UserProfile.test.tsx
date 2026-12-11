import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import UserProfile from '../UserProfile';

vi.mock('@auth0/auth0-react', () => ({
  useAuth0: () => ({
    isAuthenticated: true,
    getAccessTokenSilently: vi.fn().mockResolvedValue('header.e30.sig'),
    user: { sub: 'auth0|viewer' },
  }),
}));

vi.mock('react-hot-toast', () => ({
  default: { success: vi.fn(), error: vi.fn() },
}));

vi.mock('../../components/logs/LogList', () => ({ default: () => null }));
vi.mock('../../components/profile/AreaBreakdown', () => ({ default: () => null }));
vi.mock('../../components/profile/AnimatedUserMap', () => ({ default: () => null }));
vi.mock('../../components/profile/AvatarUploadModal', () => ({ default: () => null }));
vi.mock('../../hooks/useInfiniteLogs', () => ({
  useInfiniteLogs: () => ({
    data: undefined,
    isLoading: false,
    fetchNextPage: vi.fn(),
    hasNextPage: false,
    isFetchingNextPage: false,
  }),
}));

const profiles: Record<string, { id: number; name: string; auth0_user_id?: string }> = {};
const requestedIds: Array<string | number> = [];

vi.mock('../../hooks/useUserProfile', () => ({
  useUserProfile: vi.fn((userId: string | number) => {
    requestedIds.push(userId);
    return { data: profiles[String(userId)], isLoading: false, error: null };
  }),
  updateUserProfile: vi.fn(),
}));

function renderAt(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/profile" element={<UserProfile />} />
          <Route path="/profile/:userId" element={<UserProfile />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe('UserProfile own-profile detection', () => {
  beforeEach(() => {
    requestedIds.length = 0;
    for (const key of Object.keys(profiles)) delete profiles[key];
    profiles.me = { id: 42, name: 'viewer', auth0_user_id: 'auth0|viewer' };
    profiles['7'] = { id: 7, name: 'someone' };
  });

  it('treats /profile/<own numeric id> as the viewer’s own profile', () => {
    renderAt('/profile/42');

    expect(requestedIds).not.toContain('42');
    expect(screen.getByText('Account Information')).toBeInTheDocument();
    expect(screen.getByText('auth0|viewer')).toBeInTheDocument();
  });

  it('shows another member’s profile from the public route', () => {
    renderAt('/profile/7');

    expect(requestedIds).toContain('7');
    expect(screen.queryByText('Account Information')).not.toBeInTheDocument();
  });
});
