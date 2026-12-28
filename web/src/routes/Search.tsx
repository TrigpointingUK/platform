import { useState, useEffect } from "react";
import { useSearchParams } from "react-router-dom";
import Header from "../components/layout/Header";
import {
  useUnifiedSearch,
  useCategoryResults,
  useLogRegexSearch,
  LocationSearchResult,
  LogSearchResult,
} from "../hooks/useSearchResults";
import { SearchTile } from "../components/search/SearchTile";
import { TileSettings, TileVisibility } from "../components/search/TileSettings";
import { TrigpointResultItem } from "../components/search/results/TrigpointResultItem";
import { StationNumberResultItem } from "../components/search/results/StationNumberResultItem";
import { PlaceResultItem } from "../components/search/results/PlaceResultItem";
import { UserResultItem } from "../components/search/results/UserResultItem";
import { PostcodeResultItem } from "../components/search/results/PostcodeResultItem";
import { CoordinateResultItem } from "../components/search/results/CoordinateResultItem";
import { LogResultItem } from "../components/search/results/LogResultItem";

const STORAGE_KEY = "search-tile-visibility";
const STORAGE_KEY_SHOW_EMPTY = "search-show-empty-tiles";

function loadTileVisibility(): TileVisibility {
  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored) {
    try {
      return JSON.parse(stored);
    } catch {
      // Fall through to default
    }
  }
  return {
    trigpoints: true,
    station_numbers: true,
    places: true,
    users: true,
    postcodes: true,
    coordinates: true,
    log_substring: true,
    log_regex: true,
  };
}

function loadShowEmptyTiles(): boolean {
  const stored = localStorage.getItem(STORAGE_KEY_SHOW_EMPTY);
  return stored === "true";
}

export default function Search() {
  const [searchParams, setSearchParams] = useSearchParams();
  const query = searchParams.get("q") || "";
  const [searchQuery, setSearchQuery] = useState(query);
  const [prevQuery, setPrevQuery] = useState(query);
  const [tileVisibility, setTileVisibility] = useState<TileVisibility>(
    loadTileVisibility()
  );
  const [showEmptyTiles, setShowEmptyTiles] = useState(loadShowEmptyTiles());
  const [collapsedTiles, setCollapsedTiles] = useState<Set<string>>(new Set());

  // One request fetches the first page of every tile except log regex
  const {
    data: unifiedResults,
    isLoading: isLoadingUnified,
    isLoadingError: isSearchError,
  } = useUnifiedSearch(query);

  // Later pages are fetched per category as the visitor scrolls
  const trigpoints = useCategoryResults<LocationSearchResult>(
    "trigpoints",
    query,
    unifiedResults?.trigpoints
  );
  const stationNumbers = useCategoryResults<LocationSearchResult>(
    "station-numbers",
    query,
    unifiedResults?.station_numbers
  );
  const places = useCategoryResults<LocationSearchResult>(
    "places",
    query,
    unifiedResults?.places
  );
  const users = useCategoryResults<LocationSearchResult>(
    "users",
    query,
    unifiedResults?.users
  );
  const postcodes = useCategoryResults<LocationSearchResult>(
    "postcodes",
    query,
    unifiedResults?.postcodes
  );
  const logSubstring = useCategoryResults<LogSearchResult>(
    "logs/substring",
    query,
    unifiedResults?.log_substring
  );
  const logRegex = useLogRegexSearch(query, tileVisibility.log_regex);

  // Coordinates have no further pages
  const coordinateItems = unifiedResults?.coordinates.items ?? [];
  const coordinatesTotal = unifiedResults?.coordinates.total ?? 0;

  // Sync the search input with the URL (adjust-during-render rather than an
  // effect, per https://react.dev/learn/you-might-not-need-an-effect).
  if (query !== prevQuery) {
    setPrevQuery(query);
    setSearchQuery(query);
  }

  // Save preferences to localStorage
  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(tileVisibility));
  }, [tileVisibility]);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY_SHOW_EMPTY, showEmptyTiles.toString());
  }, [showEmptyTiles]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    if (searchQuery.trim()) {
      setSearchParams({ q: searchQuery.trim() });
    }
  };

  const toggleTileCollapse = (tileKey: string) => {
    setCollapsedTiles((prev) => {
      const next = new Set(prev);
      if (next.has(tileKey)) {
        next.delete(tileKey);
      } else {
        next.add(tileKey);
      }
      return next;
    });
  };

  const hideTile = (tileKey: keyof TileVisibility) => {
    setTileVisibility((prev) => ({
      ...prev,
      [tileKey]: false,
    }));
  };

  const shouldShowTile = (
    tileKey: keyof TileVisibility,
    totalResults: number
  ): boolean => {
    if (!tileVisibility[tileKey]) return false;
    if (totalResults > 0) return true;
    return showEmptyTiles;
  };

  if (!query || query.length < 2) {
    return (
      <div className="min-h-dvh bg-gray-50 dark:bg-gray-900">
        <title>Search | TrigpointingUK</title>
        <Header />
        <div className="container mx-auto px-4 py-8">
          <div className="max-w-2xl mx-auto text-center">
            <h1 className="text-3xl font-bold text-gray-900 dark:text-gray-100 mb-4">Search</h1>
            <p className="text-gray-600 dark:text-gray-400 mb-6">
              Enter at least 2 characters to search across trigpoints, places,
              users, logs, and more.
            </p>
            <form onSubmit={handleSearch} className="flex gap-2">
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search trigs, places, users, logs..."
                className="flex-1 px-4 py-2 border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-gray-100 placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-trig-green-500"
                autoFocus
              />
              <button
                type="submit"
                className="px-6 py-2 bg-trig-green-600 text-white rounded-md hover:bg-trig-green-700 transition-colors"
              >
                Search
              </button>
            </form>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-dvh bg-gray-50 dark:bg-gray-900">
      <title>Search | TrigpointingUK</title>
      <Header />
      <div className="container mx-auto px-4 py-6">
        {/* Search Header */}
        <div className="mb-6">
          <form onSubmit={handleSearch} className="flex gap-2 mb-4">
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search trigs, places, users, logs..."
              className="flex-1 px-4 py-2 border border-gray-300 dark:border-gray-600 rounded-md bg-white dark:bg-gray-700 text-gray-900 dark:text-gray-100 placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-trig-green-500"
            />
            <button
              type="submit"
              className="px-6 py-2 bg-trig-green-600 text-white rounded-md hover:bg-trig-green-700 transition-colors"
            >
              Search
            </button>
          </form>

          <div className="flex items-center justify-between">
            <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100">
              Search Results for "{query}"
            </h1>
            <TileSettings
              visibility={tileVisibility}
              onChange={setTileVisibility}
              showEmptyTiles={showEmptyTiles}
              onToggleShowEmpty={() => setShowEmptyTiles(!showEmptyTiles)}
            />
          </div>
        </div>

        {/* Tiles Grid */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Trigpoints Tile */}
          {shouldShowTile("trigpoints", trigpoints.total) && (
            <SearchTile
              title="Trigpoints"
              icon="📍"
              totalResults={trigpoints.total}
              items={trigpoints.items}
              isLoading={isLoadingUnified}
              isFetchingMore={trigpoints.isFetchingMore}
              hasMore={trigpoints.hasMore}
              onLoadMore={trigpoints.fetchNextPage}
              renderItem={(item) => <TrigpointResultItem item={item} />}
              categoryKey="trigpoints"
              isCollapsed={collapsedTiles.has("trigpoints")}
              onToggleCollapse={() => toggleTileCollapse("trigpoints")}
              onHide={() => hideTile("trigpoints")}
            />
          )}

          {/* Station Numbers Tile */}
          {shouldShowTile("station_numbers", stationNumbers.total) && (
            <SearchTile
              title="Station Numbers"
              icon="🔢"
              totalResults={stationNumbers.total}
              items={stationNumbers.items}
              isLoading={isLoadingUnified}
              isFetchingMore={stationNumbers.isFetchingMore}
              hasMore={stationNumbers.hasMore}
              onLoadMore={stationNumbers.fetchNextPage}
              renderItem={(item) => <StationNumberResultItem item={item} />}
              categoryKey="station_numbers"
              isCollapsed={collapsedTiles.has("station_numbers")}
              onToggleCollapse={() => toggleTileCollapse("station_numbers")}
              onHide={() => hideTile("station_numbers")}
            />
          )}

          {/* Places Tile */}
          {shouldShowTile("places", places.total) && (
            <SearchTile
              title="Places"
              icon="🏘️"
              totalResults={places.total}
              items={places.items}
              isLoading={isLoadingUnified}
              isFetchingMore={places.isFetchingMore}
              hasMore={places.hasMore}
              onLoadMore={places.fetchNextPage}
              renderItem={(item) => <PlaceResultItem item={item} />}
              categoryKey="places"
              isCollapsed={collapsedTiles.has("places")}
              onToggleCollapse={() => toggleTileCollapse("places")}
              onHide={() => hideTile("places")}
            />
          )}

          {/* Users Tile */}
          {shouldShowTile("users", users.total) && (
            <SearchTile
              title="Users"
              icon="👤"
              totalResults={users.total}
              items={users.items}
              isLoading={isLoadingUnified}
              isFetchingMore={users.isFetchingMore}
              hasMore={users.hasMore}
              onLoadMore={users.fetchNextPage}
              renderItem={(item) => <UserResultItem item={item} />}
              categoryKey="users"
              isCollapsed={collapsedTiles.has("users")}
              onToggleCollapse={() => toggleTileCollapse("users")}
              onHide={() => hideTile("users")}
            />
          )}

          {/* Postcodes Tile */}
          {shouldShowTile("postcodes", postcodes.total) && (
            <SearchTile
              title="Postcodes"
              icon="📮"
              totalResults={postcodes.total}
              items={postcodes.items}
              isLoading={isLoadingUnified}
              isFetchingMore={postcodes.isFetchingMore}
              hasMore={postcodes.hasMore}
              onLoadMore={postcodes.fetchNextPage}
              renderItem={(item) => <PostcodeResultItem item={item} />}
              categoryKey="postcodes"
              isCollapsed={collapsedTiles.has("postcodes")}
              onToggleCollapse={() => toggleTileCollapse("postcodes")}
              onHide={() => hideTile("postcodes")}
            />
          )}

          {/* Coordinates Tile */}
          {shouldShowTile("coordinates", coordinatesTotal) && (
            <SearchTile
              title="Coordinates"
              icon="🌐"
              totalResults={coordinatesTotal}
              items={coordinateItems}
              isLoading={isLoadingUnified}
              hasMore={false}
              onLoadMore={() => {}}
              renderItem={(item) => <CoordinateResultItem item={item} />}
              categoryKey="coordinates"
              isCollapsed={collapsedTiles.has("coordinates")}
              onToggleCollapse={() => toggleTileCollapse("coordinates")}
              onHide={() => hideTile("coordinates")}
            />
          )}

          {/* Log Substring Tile */}
          {shouldShowTile("log_substring", logSubstring.total) && (
            <SearchTile
              title="Log Text"
              icon="📝"
              totalResults={logSubstring.total}
              items={logSubstring.items}
              isLoading={isLoadingUnified}
              isFetchingMore={logSubstring.isFetchingMore}
              hasMore={logSubstring.hasMore}
              onLoadMore={logSubstring.fetchNextPage}
              renderItem={(item) => <LogResultItem item={item} />}
              categoryKey="log_substring"
              isCollapsed={collapsedTiles.has("log_substring")}
              onToggleCollapse={() => toggleTileCollapse("log_substring")}
              onHide={() => hideTile("log_substring")}
              useCardLayout={true}
            />
          )}

          {/* Log Regex Tile */}
          {shouldShowTile("log_regex", logRegex.total) && (
            <SearchTile
              title="Log Regex"
              icon="🔍"
              totalResults={logRegex.total}
              items={logRegex.items}
              isLoading={logRegex.isLoading}
              isFetchingMore={logRegex.isFetchingMore}
              hasMore={logRegex.hasMore}
              onLoadMore={logRegex.fetchNextPage}
              renderItem={(item) => <LogResultItem item={item} />}
              categoryKey="log_regex"
              isCollapsed={collapsedTiles.has("log_regex")}
              onToggleCollapse={() => toggleTileCollapse("log_regex")}
              onHide={() => hideTile("log_regex")}
              useCardLayout={true}
            />
          )}
        </div>

        {isSearchError && (
          <div role="alert" className="text-center py-12">
            <p className="text-xl text-gray-600 dark:text-gray-400">
              Search isn't working at the moment
            </p>
            <p className="text-gray-500 dark:text-gray-400 mt-2">
              Please try again in a few minutes
            </p>
          </div>
        )}

        {/* No Results Message */}
        {!isLoadingUnified &&
          !isSearchError &&
          !logRegex.isLoading &&
          trigpoints.total === 0 &&
          stationNumbers.total === 0 &&
          places.total === 0 &&
          users.total === 0 &&
          postcodes.total === 0 &&
          coordinatesTotal === 0 &&
          logSubstring.total === 0 &&
          logRegex.total === 0 && (
            <div className="text-center py-12">
              <p className="text-xl text-gray-600 dark:text-gray-400">
                No results found for "{query}"
              </p>
              <p className="text-gray-500 dark:text-gray-400 mt-2">
                Try a different search term or adjust your filters
              </p>
            </div>
          )}
      </div>
    </div>
  );
}

