import { useEffect } from "react";
import { useMap } from "react-leaflet";
import type { Layer } from "leaflet";
import { HeatLayer } from "leaflet.heat";

interface TrigPoint {
  wgs_lat: string | number;
  wgs_long: string | number;
}

interface HeatmapLayerProps {
  trigpoints: TrigPoint[];
}

/**
 * Heatmap layer for displaying trigpoint density
 * 
 * Used when there are too many trigpoints to render as individual markers.
 * 
 * Note: The heatmap canvas only redraws on moveend (when dragging stops).
 * This is a limitation of leaflet.heat - the canvas is positioned via CSS
 * transforms during pan, so forcing redraws mid-pan causes misalignment.
 */
export default function HeatmapLayer({
  trigpoints,
}: HeatmapLayerProps) {
  const map = useMap();
  
  useEffect(() => {
    if (!trigpoints || trigpoints.length === 0) {
      console.log('HeatmapLayer: No trigpoints to display');
      return;
    }
    
    console.log(`HeatmapLayer: Rendering ${trigpoints.length} trigpoints`);
    
    // Convert trigpoints to heatmap points [lat, lng, intensity]
    // Use logarithmic scaling for better representation of sparse and dense areas
    const heatmapPoints: [number, number, number][] = trigpoints.map((trig) => {
      const lat = typeof trig.wgs_lat === 'string' ? parseFloat(trig.wgs_lat) : trig.wgs_lat;
      const lng = typeof trig.wgs_long === 'string' ? parseFloat(trig.wgs_long) : trig.wgs_long;
      // Use constant intensity - logarithmic scaling happens via max parameter
      return [lat, lng, 1.0];
    });
    
    console.log(`HeatmapLayer: Created ${heatmapPoints.length} heatmap points`);
    
    // Create heatmap layer with tuned parameters.
    // leaflet.heat's bundled types extend Leaflet 2's generic Layer<Options>,
    // which @types/leaflet 1.9 doesn't have, so TypeScript loses the Layer
    // methods. At runtime it extends Leaflet 1.9's Layer, hence the cast.
    const heatLayer = new HeatLayer(heatmapPoints, {
      // Smaller radius for better definition of coastlines and boundaries
      radius: 15,
      // Less blur for more granular detail
      blur: 10,
      maxZoom: 17,
      // Higher max value creates logarithmic-like effect - dense areas don't dominate
      max: 3.0,
      // Lower minimum opacity so sparse areas still show
      minOpacity: 0.2,
      // More subtle, cooler gradient - less jarring transition
      gradient: {
        0.0: 'rgba(0, 0, 180, 0)',      // Transparent blue
        0.2: 'rgba(0, 100, 255, 0.3)',  // Light blue
        0.4: 'rgba(0, 180, 180, 0.5)',  // Cyan
        0.6: 'rgba(100, 200, 100, 0.6)', // Light green
        0.8: 'rgba(255, 200, 0, 0.7)',  // Amber
        1.0: 'rgba(255, 100, 0, 0.8)',  // Orange (not aggressive red)
      },
    }) as unknown as Layer;
    
    console.log('HeatmapLayer: Adding layer to map');
    
    // Add to map
    heatLayer.addTo(map);
    
    // Cleanup
    return () => {
      console.log('HeatmapLayer: Removing layer from map');
      map.removeLayer(heatLayer);
    };
  }, [map, trigpoints]);
  
  return null;
}

