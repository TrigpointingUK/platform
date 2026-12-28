import { Map as LeafletMap } from "leaflet";

// When a drag ends with a flick, Leaflet waits for the next animation frame
// before gliding the map on, and doesn't cancel that if the map is removed
// first, e.g. by swiping back to the previous page. panBy() then throws, as the
// map's pane has gone (PLATFORM-WEB-6). Importing this file makes every map
// ignore pans once it has been removed.
LeafletMap.addInitHook(function (this: LeafletMap) {
  this.on("unload", () => {
    this.panBy = () => this;
  });
});
