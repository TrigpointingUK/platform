import { describe, it, expect, vi } from 'vitest';
import type { Photo } from '../../lib/api';

vi.mock('photoswipe', () => ({ default: class {} }));

import { createMetadataOverlay } from '../usePhotoSwipe';

const photo: Photo = {
  id: 1,
  log_id: 2,
  user_id: 3,
  icon_url: 'https://photos.example/i.jpg',
  photo_url: 'https://photos.example/p.jpg',
  caption: 'Summit view',
  type: 'T',
  filesize: 2048,
  height: 600,
  width: 800,
  icon_filesize: 100,
  icon_height: 90,
  icon_width: 120,
  text_desc: 'Looking north',
  license: 'Y',
  user_name: 'Alice',
  trig_id: 4,
  trig_name: 'Ben Nevis',
  log_date: '2026-01-02',
};

function render(overrides: Record<string, unknown> = {}): HTMLElement {
  const el = document.createElement('div');
  el.innerHTML = createMetadataOverlay({ ...photo, ...overrides } as Photo, true);
  return el;
}

const PAYLOAD = `"'><img src=x onerror="alert(1)"><script>alert(1)</script>`;

describe('createMetadataOverlay', () => {
  it.each(['caption', 'text_desc', 'trig_name', 'user_name', 'type', 'license'])(
    'shows markup in %s as text instead of parsing it',
    (field) => {
      const el = render({ [field]: PAYLOAD });

      expect(el.querySelector('img, script')).toBeNull();
      expect(el.textContent).toContain(PAYLOAD);
    },
  );

  it.each(['id', 'log_id', 'user_id', 'trig_id', 'width', 'height'])(
    'does not let %s break out of its attribute or text',
    (field) => {
      const el = render({ [field]: PAYLOAD });

      expect(el.querySelector('img, script')).toBeNull();
      expect(el.querySelector('[onerror]')).toBeNull();
    },
  );

  it('keeps the normal content and links', () => {
    const el = render({ caption: 'Tom & Jerry <3', text_desc: "It's 5\" wide" });

    expect(el.querySelector('.pswp__caption-title')?.textContent).toBe('Tom & Jerry <3');
    expect(el.querySelector('.pswp__caption-desc')?.textContent).toBe('It\'s 5" wide');
    expect(el.querySelector('.pswp__caption-location')?.textContent).toBe('TP0004 · Ben Nevis');
    expect(el.querySelector('.pswp__caption-user')?.textContent).toBe('By Alice');
    expect([...el.querySelectorAll('a')].map((a) => a.getAttribute('href'))).toEqual([
      '/logs/2',
      '/profile/3',
      '/trigs/4',
    ]);
  });
});
