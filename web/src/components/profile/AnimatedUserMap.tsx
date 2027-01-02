/**
 * Animated user map component.
 *
 * Displays a canvas-based animated visualisation of a user's trig logging history,
 * showing dots appearing chronologically on a UK map with pulsing effects.
 */

import { useRef, useEffect, useState, useCallback, useMemo } from "react";
import {
  Play,
  Pause,
  SkipBack,
  Volume2,
  VolumeX,
  ChevronsLeft,
  ChevronsRight,
  ChevronLeft,
  ChevronRight,
  SkipForward,
} from "lucide-react";
import {
  useUserLogTimeline,
  type TimelineEntry,
} from "../../hooks/useUserLogTimeline";
import {
  latLonToScaledPixel,
  MAP_DIMENSIONS,
  getLogColourHex,
} from "../../lib/mapCalibration";
import { useTheme } from "../../hooks/useTheme";
import Spinner from "../ui/Spinner";

/** Map colour schemes for light and dark modes */
const MAP_COLOURS = {
  light: {
    sea: "#ffffff",
    land: "#d9d2ca", // 25% warm grey
    coastline: "#a0998f", // Subtle dark coastline
    coastlineWidth: 1,
  },
  dark: {
    sea: "#1f2937", // gray-800
    land: "#374151", // gray-700
    coastline: "#4b5563", // gray-600
    coastlineWidth: 0.5,
  },
};

interface AnimatedUserMapProps {
  userId: number | string;
  /** Auto-play animation on mount */
  autoPlay?: boolean;
  /** Height of the map container in pixels */
  height?: number;
}

/** Playback speed options */
const SPEED_OPTIONS = [
  { label: "0.1x", value: 0.1 },
  { label: "1x", value: 1 },
  { label: "10x", value: 10 },
];

/** Month name abbreviations */
const MONTH_NAMES = [
  "Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

/** Dot configuration */
const DOT_SIZE = 3; // Base size in pixels
const PULSE_SIZE = 8; // Size during pulse animation
const PULSE_DURATION = 200; // Duration of pulse in ms
const HEAT_TRAIL_LENGTH = 20; // Number of recent dots at full opacity
const FADE_OPACITY = 0.6; // Opacity for older dots

/** Base delay between logs in ms (at 1x speed) */
const BASE_DELAY = 50;

/**
 * Most steps in one playback, so 1x takes about 30 seconds at most. Members with
 * more dates than this have several dates added per step; one date per step would
 * take the busiest over two minutes.
 */
const MAX_STEPS = 600;

interface Dot {
  x: number;
  y: number;
  colour: string;
}

/** Dots added in one playback step, which pulse for PULSE_DURATION */
interface Pulse {
  from: number; // Index of the first dot added
  addedAt: number;
}

/**
 * The map with every dot that will not change again already drawn on it. Each
 * frame then only draws the newest dots, however many logs a member has.
 */
interface SettledLayer {
  canvas: HTMLCanvasElement;
  dots: Dot[];
  colours: (typeof MAP_COLOURS)["light"];
  count: number; // Dots drawn so far
}

/** Recolour the map image on an offscreen canvas */
function createColouredMap(
  image: HTMLImageElement,
  width: number,
  height: number,
  colour: string
): HTMLCanvasElement {
  const offscreen = document.createElement("canvas");
  offscreen.width = width;
  offscreen.height = height;
  const offCtx = offscreen.getContext("2d");
  if (!offCtx) return offscreen;

  // Draw the map image
  offCtx.drawImage(image, 0, 0, width, height);

  // Use source-in to recolour just the opaque pixels
  offCtx.globalCompositeOperation = "source-in";
  offCtx.fillStyle = colour;
  offCtx.fillRect(0, 0, width, height);

  return offscreen;
}

/** Draw the sea, coastline and land, without any dots */
function drawBaseMap(
  ctx: CanvasRenderingContext2D,
  image: HTMLImageElement,
  width: number,
  height: number,
  colours: SettledLayer["colours"]
) {
  ctx.globalAlpha = 1;
  ctx.fillStyle = colours.sea;
  ctx.fillRect(0, 0, width, height);

  // Coastline (slightly expanded map in coastline colour)
  if (colours.coastlineWidth > 0) {
    const expand = colours.coastlineWidth * 2;
    ctx.drawImage(
      createColouredMap(image, width, height, colours.coastline),
      -expand / 2,
      -expand / 2,
      width + expand,
      height + expand
    );
  }

  // Land on top
  ctx.drawImage(createColouredMap(image, width, height, colours.land), 0, 0);
}

export default function AnimatedUserMap({
  userId,
  autoPlay = true,
  height: preferredHeight = 400,
}: AnimatedUserMapProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const mapImageRef = useRef<HTMLImageElement | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const settledRef = useRef<SettledLayer | null>(null);
  const pulsesRef = useRef<Pulse[]>([]);

  // Theme
  const { resolvedTheme } = useTheme();
  const mapColours = MAP_COLOURS[resolvedTheme];

  // Measure available container width for responsive sizing
  const [containerWidth, setContainerWidth] = useState<number | null>(null);

  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;

    const updateWidth = () => {
      setContainerWidth(element.clientWidth);
    };
    updateWidth();

    if (typeof ResizeObserver === "undefined") return;

    const observer = new ResizeObserver(() => updateWidth());
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // State
  const [isPlaying, setIsPlaying] = useState(false);
  const [isComplete, setIsComplete] = useState(false);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [speed, setSpeed] = useState(1);
  const [soundEnabled, setSoundEnabled] = useState(false);
  const [currentDate, setCurrentDate] = useState<string | null>(null);
  const [mapLoaded, setMapLoaded] = useState(false);
  const [overlaysVisible, setOverlaysVisible] = useState(true);
  const overlayFadeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Start overlay fade timer (3s delay, then fade to invisible)
  const startOverlayFade = useCallback(() => {
    // Clear any existing timer
    if (overlayFadeTimerRef.current) {
      clearTimeout(overlayFadeTimerRef.current);
    }
    // Start new timer - 3 second delay before fade begins
    overlayFadeTimerRef.current = setTimeout(() => {
      setOverlaysVisible(false);
    }, 3000);
  }, []);

  // Cancel overlay fade and show overlays
  const cancelOverlayFade = useCallback(() => {
    if (overlayFadeTimerRef.current) {
      clearTimeout(overlayFadeTimerRef.current);
      overlayFadeTimerRef.current = null;
    }
    setOverlaysVisible(true);
  }, []);

  // Fetch timeline data
  const { data: timeline, isLoading, error } = useUserLogTimeline(userId);

  // Calculate canvas dimensions maintaining aspect ratio, capped to container width
  const idealWidth = Math.round(
    (preferredHeight * MAP_DIMENSIONS.width) / MAP_DIMENSIONS.height
  );
  const canvasWidth =
    containerWidth ? Math.min(idealWidth, containerWidth) : idealWidth;
  const height = Math.round(
    (canvasWidth * MAP_DIMENSIONS.height) / MAP_DIMENSIONS.width
  );

  // Group logs by date for batching
  const logsByDate = useMemo(() => {
    if (!timeline) return new Map<string, TimelineEntry[]>();
    const grouped = new Map<string, TimelineEntry[]>();
    for (const entry of timeline) {
      const dateKey = entry.date || "unknown";
      const existing = grouped.get(dateKey) || [];
      existing.push(entry);
      grouped.set(dateKey, existing);
    }
    return grouped;
  }, [timeline]);

  // Get unique dates in order
  const orderedDates = useMemo(() => Array.from(logsByDate.keys()), [logsByDate]);

  // Every dot in the order it appears, and how many are showing once each date
  // has been added
  const { dots, dotCounts } = useMemo(() => {
    const dots: Dot[] = [];
    const dotCounts: number[] = [];
    for (const entries of logsByDate.values()) {
      for (const entry of entries) {
        const { x, y } = latLonToScaledPixel(entry.lat, entry.lon, canvasWidth, height);
        dots.push({ x, y, colour: getLogColourHex(entry.colour) });
      }
      dotCounts.push(dots.length);
    }
    return { dots, dotCounts };
  }, [logsByDate, canvasWidth, height]);

  // currentIndex dates have been added so far
  const shownCount = currentIndex > 0 ? (dotCounts[currentIndex - 1] ?? dots.length) : 0;

  // Current year and month for display (e.g., "Nov 2024")
  const currentYearMonth = useMemo(() => {
    if (!currentDate || currentDate === "unknown") return null;
    const parts = currentDate.split("-");
    const year = parts[0];
    const monthNum = parseInt(parts[1], 10);
    const month = MONTH_NAMES[monthNum - 1] || "";
    return month ? `${month} ${year}` : year;
  }, [currentDate]);

  // Load map image
  useEffect(() => {
    const img = new Image();
    img.onload = () => {
      mapImageRef.current = img;
      setMapLoaded(true);
    };
    img.onerror = () => {
      console.error("Failed to load map image");
    };
    img.src = "/ukmap.png";
  }, []);

  // Play tick sound
  const playTick = useCallback(() => {
    if (!soundEnabled) return;

    try {
      if (!audioContextRef.current) {
        audioContextRef.current = new AudioContext();
      }
      const ctx = audioContextRef.current;
      const oscillator = ctx.createOscillator();
      const gainNode = ctx.createGain();

      oscillator.connect(gainNode);
      gainNode.connect(ctx.destination);

      oscillator.frequency.value = 800;
      oscillator.type = "sine";

      gainNode.gain.setValueAtTime(0.1, ctx.currentTime);
      gainNode.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.05);

      oscillator.start(ctx.currentTime);
      oscillator.stop(ctx.currentTime + 0.05);
    } catch {
      // Audio not available
    }
  }, [soundEnabled]);

  // Draw the map and dots. Returns true while any dot is still pulsing.
  const draw = useCallback((): boolean => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    const mapImage = mapImageRef.current;

    if (!canvas || !ctx || !mapImage) return false;

    const now = Date.now();
    const pulses = pulsesRef.current.filter((p) => now - p.addedAt < PULSE_DURATION);
    pulsesRef.current = pulses;

    // Dots older than both the trail and any pulse never change again
    const trailStart = Math.max(0, shownCount - HEAT_TRAIL_LENGTH);
    const settledCount = Math.min(trailStart, pulses[0]?.from ?? trailStart);

    let settled = settledRef.current;
    if (
      !settled ||
      settled.dots !== dots ||
      settled.colours !== mapColours ||
      settled.count > settledCount
    ) {
      const layer = document.createElement("canvas");
      layer.width = canvas.width;
      layer.height = canvas.height;
      const layerCtx = layer.getContext("2d");
      if (!layerCtx) return false;
      drawBaseMap(layerCtx, mapImage, layer.width, layer.height, mapColours);
      settled = { canvas: layer, dots, colours: mapColours, count: 0 };
      settledRef.current = settled;
    }
    if (settled.count < settledCount) {
      const layerCtx = settled.canvas.getContext("2d");
      if (!layerCtx) return false;
      layerCtx.globalAlpha = FADE_OPACITY;
      for (let i = settled.count; i < settledCount; i++) {
        const dot = dots[i];
        layerCtx.fillStyle = dot.colour;
        layerCtx.fillRect(dot.x - DOT_SIZE / 2, dot.y - DOT_SIZE / 2, DOT_SIZE, DOT_SIZE);
      }
      settled.count = settledCount;
    }

    ctx.globalAlpha = 1;
    ctx.drawImage(settled.canvas, 0, 0);

    // Draw the trail and pulsing dots on top
    let pulseIndex = -1;
    for (let i = settledCount; i < shownCount; i++) {
      const dot = dots[i];
      while (pulseIndex + 1 < pulses.length && pulses[pulseIndex + 1].from <= i) {
        pulseIndex++;
      }
      const isPulsing = pulseIndex >= 0;
      // 0 when just added, 1 once the pulse is over
      const progress = isPulsing ? (now - pulses[pulseIndex].addedAt) / PULSE_DURATION : 1;
      const size = PULSE_SIZE - (PULSE_SIZE - DOT_SIZE) * progress;

      // Draw dot as square
      ctx.globalAlpha = isPulsing || i >= trailStart ? 1 : FADE_OPACITY;
      ctx.fillStyle = dot.colour;
      ctx.fillRect(dot.x - size / 2, dot.y - size / 2, size, size);

      // Add glow effect for pulsing dots
      if (isPulsing) {
        ctx.globalAlpha = 0.3 * (1 - progress);
        ctx.fillRect(dot.x - size, dot.y - size, size * 2, size * 2);
      }
    }

    ctx.globalAlpha = 1;
    return pulses.length > 0;
  }, [dots, shownCount, mapColours]);

  // Redraw when anything changes, then on every frame until the pulses finish
  useEffect(() => {
    if (!mapLoaded) return;

    let animationId = 0;
    const animate = () => {
      if (draw()) {
        animationId = requestAnimationFrame(animate);
      }
    };
    animate();

    return () => cancelAnimationFrame(animationId);
  }, [draw, mapLoaded]);

  // Add the next date's logs, or several dates' for a long history
  const datesPerStep = Math.ceil(orderedDates.length / MAX_STEPS);
  const processNextBatch = useCallback(() => {
    const nextIndex = Math.min(currentIndex + datesPerStep, orderedDates.length);
    if (nextIndex <= currentIndex) return;

    pulsesRef.current.push({ from: shownCount, addedAt: Date.now() });
    setCurrentDate(orderedDates[nextIndex - 1]);
    setCurrentIndex(nextIndex);
    playTick();
  }, [currentIndex, datesPerStep, orderedDates, shownCount, playTick]);

  // Animation timer
  useEffect(() => {
    if (!isPlaying) return;

    // Check if we're done - use setTimeout to avoid setState in effect body
    if (currentIndex >= orderedDates.length) {
      setTimeout(() => {
        setIsPlaying(false);
        setIsComplete(true);
      }, 0);
      return;
    }

    // Schedule next batch
    const delay = BASE_DELAY / speed;
    const timeoutId = setTimeout(() => {
      processNextBatch();
    }, delay);

    return () => clearTimeout(timeoutId);
  }, [isPlaying, currentIndex, orderedDates.length, speed, processNextBatch]);

  // Trigger overlay fade when sequence completes
  useEffect(() => {
    if (isComplete) {
      startOverlayFade();
    }
    return () => {
      // Cleanup timer on unmount
      if (overlayFadeTimerRef.current) {
        clearTimeout(overlayFadeTimerRef.current);
      }
    };
  }, [isComplete, startOverlayFade]);

  // Auto-play on mount - using a ref to track if we've already started
  const hasAutoPlayed = useRef(false);
  useEffect(() => {
    if (autoPlay && timeline && timeline.length > 0 && mapLoaded && !isComplete && !hasAutoPlayed.current) {
      hasAutoPlayed.current = true;
      // Use setTimeout to avoid setState warning in effect
      setTimeout(() => setIsPlaying(true), 0);
    }
  }, [autoPlay, timeline, mapLoaded, isComplete]);

  // Show the logs from the first `count` dates straight away, without a pulse
  const showDates = useCallback((count: number, date: string | null) => {
    pulsesRef.current = [];
    setCurrentIndex(count);
    setCurrentDate(date);
  }, []);

  // Handlers
  const handlePlayPause = () => {
    cancelOverlayFade(); // Show overlays when user interacts
    if (isComplete) {
      // Reset and play
      showDates(0, null);
      setIsComplete(false);
      setIsPlaying(true);
    } else {
      setIsPlaying(!isPlaying);
    }
  };

  const handleReplay = () => {
    cancelOverlayFade(); // Show overlays when user interacts
    showDates(0, null);
    setIsComplete(false);
    setIsPlaying(true);
  };

  const handleSpeedChange = (newSpeed: number) => {
    setSpeed(newSpeed);
  };

  const handleScrub = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!timeline || orderedDates.length === 0) return;

    const rect = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const progress = x / rect.width;
    const targetIndex = Math.floor(progress * orderedDates.length);

    showDates(Math.min(targetIndex + 1, orderedDates.length), orderedDates[targetIndex] || null);
    setIsComplete(targetIndex >= orderedDates.length - 1);
    setIsPlaying(false);
  };

  // Jump to a specific index and rebuild dots
  // overrideDate: if provided, display this date instead of the actual log date
  const jumpToIndex = useCallback(
    (targetIndex: number, overrideDate?: string) => {
      if (!timeline || orderedDates.length === 0) return;

      // Clamp to valid range
      const clampedIndex = Math.max(0, Math.min(targetIndex, orderedDates.length - 1));

      showDates(clampedIndex + 1, overrideDate || orderedDates[clampedIndex] || null);
      setIsComplete(clampedIndex >= orderedDates.length - 1);
      setIsPlaying(false);
    },
    [timeline, orderedDates, showDates]
  );

  // Skip by year (direction: -1 for back, +1 for forward)
  // Shows the target date (current + direction years) regardless of actual log dates
  const skipByYear = useCallback(
    (direction: number) => {
      if (!orderedDates.length) return;

      // Get current date components (use first log date if not started)
      const baseDateKey = currentDate || orderedDates[0];
      if (!baseDateKey || baseDateKey === "unknown") return;

      const [yearStr, monthStr] = baseDateKey.split("-");
      const baseYear = parseInt(yearStr, 10);
      const baseMonth = monthStr || "01";

      // Calculate target date
      const targetYear = baseYear + direction;
      const targetDateKey = `${targetYear}-${baseMonth}`;

      if (direction < 0) {
        // Going backwards: find last log that is <= target date
        let targetIdx = -1;
        for (let i = orderedDates.length - 1; i >= 0; i--) {
          const d = orderedDates[i];
          if (d && d !== "unknown" && d <= targetDateKey) {
            targetIdx = i;
            break;
          }
        }
        if (targetIdx !== -1) {
          jumpToIndex(targetIdx, targetDateKey);
        } else {
          // No logs before target, jump to start but show target date
          jumpToIndex(0, targetDateKey);
        }
      } else {
        // Going forwards: find last log that is <= target date
        let targetIdx = -1;
        for (let i = orderedDates.length - 1; i >= 0; i--) {
          const d = orderedDates[i];
          if (d && d !== "unknown" && d <= targetDateKey) {
            targetIdx = i;
            break;
          }
        }
        if (targetIdx !== -1) {
          jumpToIndex(targetIdx, targetDateKey);
        } else {
          // Target is before all logs, show no dots but display target date
          showDates(0, targetDateKey);
          setIsComplete(false);
          setIsPlaying(false);
        }
      }
    },
    [orderedDates, currentDate, jumpToIndex, showDates]
  );

  // Skip by month (direction: -1 for back, +1 for forward)
  // Shows the target date (current + direction months) regardless of actual log dates
  const skipByMonth = useCallback(
    (direction: number) => {
      if (!orderedDates.length) return;

      // Get current date components (use first log date if not started)
      const baseDateKey = currentDate || orderedDates[0];
      if (!baseDateKey || baseDateKey === "unknown") return;

      const [yearStr, monthStr] = baseDateKey.split("-");
      let baseYear = parseInt(yearStr, 10);
      let baseMonth = parseInt(monthStr || "1", 10);

      // Calculate target month/year
      baseMonth += direction;
      if (baseMonth > 12) {
        baseMonth = 1;
        baseYear += 1;
      } else if (baseMonth < 1) {
        baseMonth = 12;
        baseYear -= 1;
      }

      const targetDateKey = `${baseYear}-${String(baseMonth).padStart(2, "0")}`;

      if (direction < 0) {
        // Going backwards: find last log that is <= target date
        let targetIdx = -1;
        for (let i = orderedDates.length - 1; i >= 0; i--) {
          const d = orderedDates[i];
          if (d && d !== "unknown" && d <= targetDateKey + "-31") {
            targetIdx = i;
            break;
          }
        }
        if (targetIdx !== -1) {
          jumpToIndex(targetIdx, targetDateKey);
        } else {
          // No logs before target, show no dots but display target date
          showDates(0, targetDateKey);
          setIsComplete(false);
          setIsPlaying(false);
        }
      } else {
        // Going forwards: find last log that is <= end of target month
        let targetIdx = -1;
        for (let i = orderedDates.length - 1; i >= 0; i--) {
          const d = orderedDates[i];
          if (d && d !== "unknown" && d <= targetDateKey + "-31") {
            targetIdx = i;
            break;
          }
        }
        if (targetIdx !== -1) {
          jumpToIndex(targetIdx, targetDateKey);
        } else {
          // Target is before all logs, show no dots but display target date
          showDates(0, targetDateKey);
          setIsComplete(false);
          setIsPlaying(false);
        }
      }
    },
    [orderedDates, currentDate, jumpToIndex, showDates]
  );

  // Skip to end (present day / most recent log)
  const skipToEnd = useCallback(() => {
    if (orderedDates.length > 0) {
      jumpToIndex(orderedDates.length - 1);
      // Trigger overlay fade after skipping to end
      startOverlayFade();
    }
  }, [orderedDates, jumpToIndex, startOverlayFade]);

  // Loading state
  if (isLoading) {
    return (
      <div ref={containerRef} className="w-full" style={{ maxWidth: idealWidth }}>
        <div
          className="flex items-center justify-center bg-gray-100 dark:bg-gray-800 rounded-lg w-full"
          style={{ aspectRatio: `${MAP_DIMENSIONS.width} / ${MAP_DIMENSIONS.height}` }}
        >
          <Spinner size="lg" />
        </div>
      </div>
    );
  }

  // Error state
  if (error) {
    return (
      <div ref={containerRef} className="w-full" style={{ maxWidth: idealWidth }}>
        <div
          className="flex items-center justify-center bg-gray-100 dark:bg-gray-800 rounded-lg text-red-500 w-full"
          style={{ aspectRatio: `${MAP_DIMENSIONS.width} / ${MAP_DIMENSIONS.height}` }}
        >
          Failed to load timeline
        </div>
      </div>
    );
  }

  // Empty state
  if (!timeline || timeline.length === 0) {
    return (
      <div ref={containerRef} className="w-full" style={{ maxWidth: idealWidth }}>
        <div
          className="flex items-center justify-center bg-gray-100 dark:bg-gray-800 rounded-lg text-gray-500 dark:text-gray-400 w-full"
          style={{ aspectRatio: `${MAP_DIMENSIONS.width} / ${MAP_DIMENSIONS.height}` }}
        >
          No logs to display
        </div>
      </div>
    );
  }

  // Calculate progress
  const progress =
    orderedDates.length > 0 ? currentIndex / orderedDates.length : 0;

  // Date range for display
  const firstDate = orderedDates[0];
  const lastDate = orderedDates[orderedDates.length - 1];

  return (
    <div ref={containerRef} className="relative w-full" style={{ maxWidth: idealWidth }}>
      {/* Canvas */}
      <canvas
        ref={canvasRef}
        width={canvasWidth}
        height={height}
        className="rounded-lg border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-900"
      />

      {/* Year/Month overlay */}
      {currentYearMonth && (
        <div
          className="absolute top-3 left-3 bg-black/60 text-white px-3 py-1 rounded-md font-mono text-2xl font-bold transition-opacity duration-[2000ms]"
          style={{ opacity: overlaysVisible ? 1 : 0 }}
        >
          {currentYearMonth}
        </div>
      )}

      {/* Stats overlay */}
      <div
        className="absolute top-3 right-3 bg-black/60 text-white px-3 py-1 rounded-md text-sm transition-opacity duration-[2000ms]"
        style={{ opacity: overlaysVisible ? 1 : 0 }}
      >
        <span className="font-bold">{shownCount}</span>
        <span className="text-gray-300"> / {timeline.length} logs</span>
      </div>

      {/* Timeline scrubber */}
      <div
        className="mt-2 h-2 bg-gray-200 dark:bg-gray-700 rounded-full cursor-pointer overflow-hidden"
        onClick={handleScrub}
      >
        <div
          className="h-full bg-trig-green-600 transition-all duration-100"
          style={{ width: `${progress * 100}%` }}
        />
      </div>

      {/* Date range labels */}
      <div className="flex justify-between text-xs text-gray-500 dark:text-gray-400 mt-1">
        <span>{firstDate !== "unknown" ? firstDate : "—"}</span>
        <span>{lastDate !== "unknown" ? lastDate : "—"}</span>
      </div>

      {/* Controls */}
      <div className="flex items-center justify-between mt-3 gap-2 flex-wrap">
        {/* Play/Pause and Replay */}
        <div className="flex items-center gap-1">
          <button
            onClick={handlePlayPause}
            className="p-2 rounded-full bg-trig-green-600 text-white hover:bg-trig-green-700 transition-colors"
            aria-label={isPlaying ? "Pause" : isComplete ? "Replay" : "Play"}
          >
            {isPlaying ? (
              <Pause className="w-5 h-5" />
            ) : (
              <Play className="w-5 h-5" />
            )}
          </button>
        </div>

        {/* Skip controls: |< <<year <month | month> year>> >| */}
        <div className="flex items-center gap-0.5">
          <button
            onClick={handleReplay}
            className="p-1.5 rounded bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600 transition-colors"
            aria-label="Skip to start"
            title="Skip to start"
          >
            <SkipBack className="w-4 h-4" />
          </button>
          <button
            onClick={() => skipByYear(-1)}
            className="p-1.5 rounded bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600 transition-colors"
            aria-label="Skip back one year"
            title="Year back"
          >
            <ChevronsLeft className="w-4 h-4" />
          </button>
          <button
            onClick={() => skipByMonth(-1)}
            className="p-1.5 rounded bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600 transition-colors"
            aria-label="Skip back one month"
            title="Month back"
          >
            <ChevronLeft className="w-4 h-4" />
          </button>
          <button
            onClick={() => skipByMonth(1)}
            className="p-1.5 rounded bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600 transition-colors"
            aria-label="Skip forward one month"
            title="Month forward"
          >
            <ChevronRight className="w-4 h-4" />
          </button>
          <button
            onClick={() => skipByYear(1)}
            className="p-1.5 rounded bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600 transition-colors"
            aria-label="Skip forward one year"
            title="Year forward"
          >
            <ChevronsRight className="w-4 h-4" />
          </button>
          <button
            onClick={skipToEnd}
            className="p-1.5 rounded bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600 transition-colors"
            aria-label="Skip to end"
            title="Skip to present"
          >
            <SkipForward className="w-4 h-4" />
          </button>
        </div>

        {/* Speed selector */}
        <div className="flex items-center gap-1">
          {SPEED_OPTIONS.map((option) => (
            <button
              key={option.value}
              onClick={() => handleSpeedChange(option.value)}
              className={`px-2 py-1 text-sm rounded transition-colors ${
                speed === option.value
                  ? "bg-trig-green-600 text-white"
                  : "bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600"
              }`}
            >
              {option.label}
            </button>
          ))}
        </div>

        {/* Sound toggle */}
        <button
          onClick={() => setSoundEnabled(!soundEnabled)}
          className={`p-2 rounded-full transition-colors ${
            soundEnabled
              ? "bg-trig-green-600 text-white"
              : "bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-600"
          }`}
          aria-label={soundEnabled ? "Mute" : "Unmute"}
        >
          {soundEnabled ? (
            <Volume2 className="w-5 h-5" />
          ) : (
            <VolumeX className="w-5 h-5" />
          )}
        </button>
      </div>
    </div>
  );
}

