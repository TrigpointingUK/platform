import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useInView } from "react-intersection-observer";
import { useQueryClient } from "@tanstack/react-query";
import PhotoGrid from "../components/photos/PhotoGrid";
import Spinner from "../components/ui/Spinner";
import Button from "../components/ui/Button";
import { useInfinitePhotos, PhotoViewMode } from "../hooks/useInfinitePhotos";
import { clearHistory, getHistoryStats } from "../lib/photoHistory";

export default function PhotoAlbum() {
  // Kept in the URL so that going back from a photo returns to the same list
  const [searchParams, setSearchParams] = useSearchParams();
  const viewMode: PhotoViewMode = searchParams.get('view') === 'all' ? 'all' : 'unseen';
  const setViewMode = (mode: PhotoViewMode) =>
    setSearchParams(mode === 'all' ? { view: 'all' } : {}, { replace: true });
  const [historyStats, setHistoryStats] = useState(getHistoryStats());
  const queryClient = useQueryClient();

  const {
    data,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
    isFetchNextPageError,
    isLoading,
    error,
  } = useInfinitePhotos({ mode: viewMode });

  // Intersection observer to trigger loading more photos
  const { ref: loadMoreRef, inView } = useInView({
    threshold: 0,
    rootMargin: "200px", // Start loading 200px before reaching the trigger
  });

  // Flatten all pages into a single array
  const allPhotos = data?.pages.flatMap((page) => page.items) || [];

  // After a failed page, wait for the visitor to ask again
  const canAutoFetch = hasNextPage && !isFetchingNextPage && !isFetchNextPageError;

  // Auto-fetch when scrolling into view. Depends on data so that it runs after
  // every page, even one that arrives too quickly to render as fetching.
  useEffect(() => {
    if (inView && canAutoFetch) {
      fetchNextPage();
    }
  }, [inView, canAutoFetch, data, fetchNextPage]);

  // Auto-fetch more pages if we have no photos but there are more pages available
  // This handles the case where all photos in current pages are filtered out
  useEffect(() => {
    if (canAutoFetch && allPhotos.length === 0 && viewMode === 'unseen') {
      fetchNextPage();
    }
  }, [canAutoFetch, data, allPhotos.length, viewMode, fetchNextPage]);

  // Still looking for photos that haven't been seen (no state needed)
  const isSearching =
    hasNextPage && !isFetchNextPageError && allPhotos.length === 0 && viewMode === 'unseen';

  // Update history stats periodically
  useEffect(() => {
    const interval = setInterval(() => {
      setHistoryStats(getHistoryStats());
    }, 3000);
    return () => clearInterval(interval);
  }, []);

  const handleClearHistory = () => {
    clearHistory();
    setHistoryStats(getHistoryStats());
    // Start again from the newest photo, without the old history
    queryClient.resetQueries({ queryKey: ["photos", "infinite"] });
  };

  // If only a later page failed, keep the photos already loaded
  if (error && !data) {
    return (
      <>
        <title>Photo Album | TrigpointingUK</title>
        <div className="max-w-7xl mx-auto">
          <h1 className="text-3xl font-bold text-gray-800 dark:text-gray-100 mb-6">Photo Gallery</h1>
          <div className="bg-red-50 dark:bg-red-900/30 border border-red-200 dark:border-red-700 rounded-lg p-6 text-center">
            <p className="text-red-600 dark:text-red-300 mb-4">
              Failed to load photos. Please try again later.
            </p>
            <Button onClick={() => window.location.reload()}>Reload Page</Button>
          </div>
        </div>
      </>
    );
  }

  const loadMoreError = isFetchNextPageError && !isFetchingNextPage && (
    <div className="py-4 text-center">
      <p className="text-red-600 dark:text-red-300 mb-4">Couldn't load more photos.</p>
      <Button onClick={() => fetchNextPage()}>Try again</Button>
    </div>
  );

  return (
    <>
      <title>Photo Album | TrigpointingUK</title>
      <div className="max-w-7xl mx-auto">
        {/* Header */}
        <div className="mb-6">
          <div className="flex flex-wrap items-start justify-between gap-4 mb-4">
            <div>
              <h1 className="text-3xl font-bold text-gray-800 dark:text-gray-100 mb-2">Photo Gallery</h1>
              <p className="text-gray-600 dark:text-gray-400">
                {isLoading ? (
                  "Loading photos..."
                ) : (
                  <>
                    {allPhotos.length.toLocaleString()} {viewMode === 'unseen' ? 'unseen ' : ''}photo{allPhotos.length !== 1 ? 's' : ''} loaded
                    {viewMode === 'unseen' && historyStats.totalPhotosViewed > 0 && (
                      <span className="text-sm text-gray-500 dark:text-gray-400 ml-2">
                        ({historyStats.totalPhotosViewed.toLocaleString()} previously viewed)
                      </span>
                    )}
                  </>
                )}
              </p>
            </div>
            
            {/* View Mode Controls */}
            <div className="flex flex-wrap gap-2">
              <div className="flex gap-1 bg-gray-100 dark:bg-gray-700 rounded-lg p-1">
                <button
                  onClick={() => setViewMode('unseen')}
                  className={`px-4 py-2 rounded-md text-sm font-medium transition-colors ${
                    viewMode === 'unseen'
                      ? 'bg-white dark:bg-gray-800 text-trig-green-600 shadow-sm'
                      : 'text-gray-600 dark:text-gray-300 hover:text-gray-900 dark:hover:text-gray-100'
                  }`}
                >
                  Unseen Photos
                </button>
                <button
                  onClick={() => setViewMode('all')}
                  className={`px-4 py-2 rounded-md text-sm font-medium transition-colors ${
                    viewMode === 'all'
                      ? 'bg-white dark:bg-gray-800 text-trig-green-600 shadow-sm'
                      : 'text-gray-600 dark:text-gray-300 hover:text-gray-900 dark:hover:text-gray-100'
                  }`}
                >
                  All Photos
                </button>
              </div>
              
              {historyStats.totalPhotosViewed > 0 && (
                <Button
                  onClick={handleClearHistory}
                  variant="secondary"
                  className="text-sm"
                >
                  Reset History
                </Button>
              )}
            </div>
          </div>
        </div>

        {/* Loading State */}
        {isLoading && (
          <div className="py-12">
            <Spinner size="lg" />
            <p className="text-center text-gray-600 dark:text-gray-400 mt-4">Loading photos...</p>
          </div>
        )}

        {/* Photo Grid */}
        {!isLoading && allPhotos.length > 0 && (
          <>
            <PhotoGrid
              photos={allPhotos}
            />

            {/* Load More Trigger */}
            <div ref={loadMoreRef} className="py-8 text-center">
              {isFetchingNextPage && (
                <>
                  <Spinner size="md" />
                  <p className="text-gray-600 dark:text-gray-400 mt-4">Loading more photos...</p>
                </>
              )}
              {loadMoreError}
              {!hasNextPage && allPhotos.length > 0 && (
                <p className="text-gray-500 dark:text-gray-400">
                  You've reached the end! {allPhotos.length.toLocaleString()}{" "}
                  {viewMode === 'unseen' ? 'unseen ' : ''}photo{allPhotos.length !== 1 ? 's' : ''} loaded.
                </p>
              )}
            </div>
          </>
        )}

        {/* Empty State / Searching State */}
        {!isLoading && allPhotos.length === 0 && loadMoreError}
        {!isLoading && !isSearching && !loadMoreError && allPhotos.length === 0 && (
          <div className="text-center py-12">
            <div className="text-6xl mb-4">📷</div>
            {viewMode === 'unseen' ? (
              <>
                <p className="text-gray-600 dark:text-gray-400 text-lg mb-4">
                  You've seen all the photos!
                </p>
                <Button onClick={handleClearHistory}>Reset History</Button>
              </>
            ) : (
              <p className="text-gray-600 dark:text-gray-400 text-lg">No photos found</p>
            )}
          </div>
        )}

        {/* Searching State */}
        {!isLoading && isSearching && allPhotos.length === 0 && (
          <div className="text-center py-12">
            <Spinner size="lg" />
            <p className="text-gray-600 dark:text-gray-400 text-lg mt-4">
              {viewMode === 'unseen' 
                ? "Finding photos you haven't seen..." 
                : "Loading photos..."}
            </p>
          </div>
        )}
      </div>
    </>
  );
}

