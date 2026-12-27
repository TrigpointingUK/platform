import { useEffect } from "react";
import { useMap } from "react-leaflet";
import type { Map as LeafletMap } from "leaflet";

// Added to a control while an open popup overlaps it. Not pointer-events-none:
// Leaflet's controls set pointer-events themselves, so would still take taps.
const OVERLAPPED_CLASSES = ["opacity-0", "invisible"];

/**
 * Hide map controls while an open popup overlaps them. The controls sit above
 * all of Leaflet's panes (popups can't be raised over them without lifting
 * the whole map), so they get out of the way instead.
 */
export default function PopupOverlapWatcher({
  getTargets,
}: {
  getTargets: (map: LeafletMap) => (HTMLElement | null | undefined)[];
}) {
  const map = useMap();

  useEffect(() => {
    let frame = 0;
    let open = false;
    const check = () => {
      cancelAnimationFrame(frame);
      // After Leaflet has positioned (and auto-panned) the popup
      frame = requestAnimationFrame(() => {
        const popup = open ? map.getContainer().querySelector(".leaflet-popup:last-of-type") : null;
        const a = popup?.getBoundingClientRect();
        for (const target of getTargets(map)) {
          if (!target) continue;
          const b = target.getBoundingClientRect();
          const overlapping =
            !!a && a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
          for (const cls of OVERLAPPED_CLASSES) target.classList.toggle(cls, overlapping);
        }
      });
    };
    // A closing popup lingers in the DOM while it fades out, so track
    // whether one is open rather than trusting the DOM alone
    const opened = () => {
      open = true;
      check();
    };
    const closed = () => {
      open = false;
      check();
    };
    map.on("popupopen", opened);
    map.on("popupclose", closed);
    map.on("move zoomend", check);
    return () => {
      cancelAnimationFrame(frame);
      map.off("popupopen", opened);
      map.off("popupclose", closed);
      map.off("move zoomend", check);
    };
  }, [map, getTargets]);

  return null;
}
