import { useEffect, useRef, useState } from "react";
import type { Map as LeafletMap } from "leaflet";
import { Locate } from "lucide-react";

interface LocationButtonProps {
  onLocationFound?: (lat: number, lon: number) => void;
  className?: string;
  map: LeafletMap; // Map instance (required when used outside MapContainer)
}

/**
 * Button to center the map on the user's current location
 * 
 * Requests geolocation permission if needed and handles errors gracefully.
 * For use outside MapContainer - requires map prop.
 */
export default function LocationButton({
  onLocationFound,
  className = "",
  map,
}: LocationButtonProps) {
  const [isLocating, setIsLocating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // A location request can't be cancelled, and its answer can arrive after the
  // user has left the page or switched to a layer that replaces the map. Keep
  // hold of the current map, as Leaflet throws if a removed one is moved.
  const currentRef = useRef<Pick<LocationButtonProps, "map" | "onLocationFound"> | null>(null);
  useEffect(() => {
    currentRef.current = { map, onLocationFound };
    return () => {
      currentRef.current = null;
    };
  }, [map, onLocationFound]);
  
  const handleLocate = () => {
    setIsLocating(true);
    setError(null);
    
    if (!navigator.geolocation) {
      setError("Geolocation not supported");
      setIsLocating(false);
      return;
    }
    
    navigator.geolocation.getCurrentPosition(
      (position) => {
        const current = currentRef.current;
        if (!current) return;

        const { latitude, longitude } = position.coords;
        
        // Center map on user's location with zoom 2 levels out from current
        const currentZoom = current.map.getZoom();
        const targetZoom = Math.max(currentZoom - 2, current.map.getMinZoom());
        current.map.setView([latitude, longitude], targetZoom);
        
        current.onLocationFound?.(latitude, longitude);
        
        setIsLocating(false);
      },
      (error) => {
        console.error("Geolocation error:", error);
        
        let errorMessage = "Location unavailable";
        switch (error.code) {
          case error.PERMISSION_DENIED:
            errorMessage = "Location permission denied";
            break;
          case error.POSITION_UNAVAILABLE:
            errorMessage = "Location unavailable";
            break;
          case error.TIMEOUT:
            errorMessage = "Location request timed out";
            break;
        }
        
        setError(errorMessage);
        setIsLocating(false);
        
        // Clear error after 3 seconds
        setTimeout(() => setError(null), 3000);
      },
      {
        enableHighAccuracy: true,
        timeout: 10000,
        maximumAge: 0,
      }
    );
  };
  
  return (
    <div className={className}>
      <button
        onClick={handleLocate}
        disabled={isLocating}
        className={`bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 p-2 rounded-lg shadow-md dark:shadow-gray-900/50 transition-colors ${
          isLocating ? 'opacity-50 cursor-not-allowed' : ''
        }`}
        title="Center on my location"
      >
        <Locate
          size={20}
          className={`text-trig-green-600 ${isLocating ? 'animate-pulse' : ''}`}
        />
      </button>
      
      {error && (
        <div className="absolute top-full mt-2 right-0 bg-red-100 dark:bg-red-900/50 border border-red-300 dark:border-red-700 text-red-700 dark:text-red-300 px-3 py-2 rounded text-xs whitespace-nowrap">
          {error}
        </div>
      )}
    </div>
  );
}

