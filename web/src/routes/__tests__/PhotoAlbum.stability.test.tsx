/**
 * The album against a fake API with 200 photos and the real viewing history:
 * rotating a photo used to refetch every page, and in 'unseen' mode replaced
 * them all with photos not seen yet.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import PhotoAlbum from '../PhotoAlbum';
import { updateRotatedPhoto } from '../../lib/queryInvalidation';
import { addViewedRange, getViewedRanges } from '../../lib/photoHistory';
import type { Photo } from '../../lib/api';

const view = vi.hoisted(() => ({ inView: false }));
vi.mock('react-intersection-observer', () => ({
  useInView: () => ({ ref: () => {}, inView: view.inView }),
}));
vi.mock('../../components/photos/PhotoThumbnail', () => ({
  default: ({ photo }: { photo: Photo }) => <img alt={String(photo.id)} src={photo.photo_url} />,
}));

const NEWEST = 200;
let failNext = false;
const requests: (number | null)[] = [];

const photo = (id: number) =>
  ({ id, photo_url: `http://x/${id}.jpg`, icon_url: '', width: 4, height: 3 }) as Photo;

function fakeApi(input: RequestInfo | URL): Promise<Response> {
  const params = new URL(String(input)).searchParams;
  const before = params.get('before_id');
  requests.push(before === null ? null : Number(before));
  if (failNext) return Promise.reject(new Error('offline'));
  const top = before === null ? NEWEST : Number(before) - 1;
  const ids = Array.from({ length: Math.min(24, Math.max(top, 0)) }, (_, i) => top - i);
  const last = ids[ids.length - 1] ?? 0;
  return Promise.resolve(
    Response.json({
      items: ids.map(photo),
      pagination: { total: null, has_more: last > 1, next_before_id: last > 1 ? last : null },
    })
  );
}

const shown = () => screen.queryAllByRole('img').map((img) => Number(img.getAttribute('alt')));
const idsDown = (from: number, to: number) =>
  Array.from({ length: from - to + 1 }, (_, i) => from - i);

let client: QueryClient;
const album = () => (
  <MemoryRouter>
    <QueryClientProvider client={client}>
      <PhotoAlbum />
    </QueryClientProvider>
  </MemoryRouter>
);

/** Scroll to the end of the list until this many pages have been requested. */
async function scrollTo(rerender: (ui: React.ReactElement) => void, count: number) {
  view.inView = true;
  rerender(album());
  await waitFor(() => expect(requests.length).toBeGreaterThanOrEqual(count));
  view.inView = false;
  rerender(album());
  await waitFor(() => expect(client.isFetching()).toBe(0));
}

beforeEach(() => {
  localStorage.clear();
  requests.length = 0;
  failNext = false;
  view.inView = false;
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.stubGlobal('fetch', vi.fn(fakeApi));
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('PhotoAlbum', () => {
  it('keeps the same photos, and sends nothing, when one is rotated after being seen', async () => {
    const { rerender } = render(album());
    await waitFor(() => expect(shown()).toHaveLength(24));
    await scrollTo(rerender, 3);
    const before = shown();
    const sent = requests.length;
    await waitFor(() => expect(getViewedRanges()).toEqual([{ min: Math.min(...before), max: NEWEST }]), {
      timeout: 4000,
    });

    await act(() => updateRotatedPhoto(client, { ...photo(190), photo_url: 'http://x/r.jpg' }));

    await waitFor(() =>
      expect(screen.getByAltText('190')).toHaveAttribute('src', 'http://x/r.jpg')
    );
    expect(shown()).toEqual(before);
    expect(requests).toHaveLength(sent);

    // The next page follows on, although everything above it now counts as seen
    await scrollTo(rerender, sent + 1);
    expect(shown().slice(0, before.length)).toEqual(before);
    expect(shown()).toEqual(idsDown(NEWEST, Math.min(...shown())));
  });

  it('keeps a rotation made while the next page is loading', async () => {
    const { rerender } = render(album());
    await waitFor(() => expect(shown()).toHaveLength(24));
    vi.mocked(fetch).mockImplementationOnce(
      (_url, init) =>
        new Promise((_resolve, reject) =>
          init!.signal!.addEventListener('abort', () => reject(init!.signal!.reason))
        )
    );
    view.inView = true;
    rerender(album());
    await waitFor(() => expect(client.isFetching()).toBe(1));

    await act(() => updateRotatedPhoto(client, { ...photo(190), photo_url: 'http://x/r.jpg' }));

    await waitFor(() => expect(shown().length).toBeGreaterThan(24));
    expect(screen.getByAltText('190')).toHaveAttribute('src', 'http://x/r.jpg');
  });

  it('shows the same photos on return from another page', async () => {
    const first = render(album());
    await waitFor(() => expect(shown()).toHaveLength(24));
    addViewedRange(177, NEWEST);
    first.unmount();

    render(album());

    expect(shown()).toEqual(idsDown(NEWEST, 177));
    expect(requests).toEqual([null]);
  });

  it('goes straight past photos seen on earlier visits', async () => {
    addViewedRange(51, 190);

    const { rerender } = render(album());
    await waitFor(() => expect(shown()).toEqual(idsDown(NEWEST, 191)));
    await scrollTo(rerender, 2);

    expect(requests.slice(0, 2)).toEqual([null, 51]);
    expect(shown().slice(0, 34)).toEqual([...idsDown(NEWEST, 191), ...idsDown(50, 27)]);
  });

  it('keeps the photos when a later page fails, and waits to be asked again', async () => {
    const { rerender } = render(album());
    await waitFor(() => expect(shown()).toHaveLength(24));
    failNext = true;
    view.inView = true;
    rerender(album());

    const retry = await screen.findByText('Try again');
    expect(shown()).toHaveLength(24);
    expect(requests).toHaveLength(2);

    failNext = false;
    view.inView = false;
    fireEvent.click(retry);
    await waitFor(() => expect(shown()).toHaveLength(48));
  });

  it('starts again from the newest photo when the history is reset', async () => {
    addViewedRange(101, NEWEST);
    render(album());
    await waitFor(() => expect(shown()).toEqual(idsDown(100, 77)));

    fireEvent.click(screen.getByText('Reset History'));

    await waitFor(() => expect(shown()).toEqual(idsDown(NEWEST, 177)));
  });
});
