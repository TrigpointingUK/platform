import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Bell } from "lucide-react";
import { useSiteNews, useSyncNewsDismissals } from "../../hooks/useSiteNews";
import DismissNewsButton from "./DismissNewsButton";
import NewsItemContent from "./NewsItemContent";

interface NewsBellProps {
  onOpen?: () => void;
}

/**
 * The header's bell: a count of unread news, and a panel to read and dismiss
 * it. On small screens it's hidden when there's nothing unread, to leave the
 * room to the search box; the burger menu also links to the news.
 */
export default function NewsBell({ onOpen }: NewsBellProps) {
  const { unread, dismiss } = useSiteNews();
  useSyncNewsDismissals();
  const [isOpen, setIsOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const panelId = useId();

  useEffect(() => {
    if (!isOpen) return;

    const handleClickOutside = (event: MouseEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) setIsOpen(false);
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setIsOpen(false);
        buttonRef.current?.focus();
      }
    };

    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [isOpen]);

  const handleDismiss = (ids: number[]) => {
    dismiss(ids);
    // The button just pressed is about to go, so keep keyboard users in place
    panelRef.current?.focus();
  };

  const toggle = () => {
    if (!isOpen) onOpen?.();
    setIsOpen(!isOpen);
  };

  const close = () => setIsOpen(false);

  return (
    <div
      ref={containerRef}
      className={`relative ${unread.length === 0 && !isOpen ? "hidden md:block" : ""}`}
    >
      <button
        ref={buttonRef}
        type="button"
        onClick={toggle}
        aria-expanded={isOpen}
        aria-controls={isOpen ? panelId : undefined}
        aria-label={unread.length > 0 ? `Site news, ${unread.length} unread` : "Site news"}
        title="Site news"
        className="relative block p-2 rounded-md hover:bg-trig-green-700 transition-colors"
      >
        <Bell className="h-5 w-5" aria-hidden="true" />
        {unread.length > 0 && (
          <span
            aria-hidden="true"
            className="absolute -top-0.5 -right-0.5 min-w-[1.125rem] h-[1.125rem] px-1 rounded-full bg-red-600 text-white text-[0.6875rem] leading-[1.125rem] font-bold text-center"
          >
            {unread.length > 9 ? "9+" : unread.length}
          </span>
        )}
      </button>

      {isOpen && (
        <div
          ref={panelRef}
          id={panelId}
          role="region"
          aria-label="Site news"
          tabIndex={-1}
          className="fixed inset-x-2 top-16 md:absolute md:inset-x-auto md:right-0 md:top-full md:mt-2 md:w-96 max-h-[70dvh] overflow-y-auto rounded-md shadow-lg bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-600 text-gray-700 dark:text-gray-200 z-[1300] focus:outline-none"
        >
          <div className="flex items-center justify-between px-4 py-2 border-b border-gray-200 dark:border-gray-600">
            <h2 className="font-bold text-gray-800 dark:text-gray-100">Site news</h2>
            {unread.length > 0 && (
              <button
                type="button"
                onClick={() => handleDismiss(unread.map((item) => item.id))}
                className="text-sm py-1 text-trig-green-600 dark:text-trig-green-400 hover:underline"
              >
                Mark all read
              </button>
            )}
          </div>

          {unread.length === 0 ? (
            <p className="px-4 py-6 text-sm text-center text-gray-500 dark:text-gray-400">
              No unread news
            </p>
          ) : (
            <ul className="divide-y divide-gray-200 dark:divide-gray-600">
              {unread.map((item) => (
                <li key={item.id} className="flex gap-2 px-4 py-3">
                  <NewsItemContent item={item} onFollowLink={close} />
                  <DismissNewsButton
                    title={item.title}
                    onClick={() => handleDismiss([item.id])}
                  />
                </li>
              ))}
            </ul>
          )}

          <Link
            to="/news"
            onClick={close}
            className="block px-4 py-2 text-sm text-center border-t border-gray-200 dark:border-gray-600 text-trig-green-600 dark:text-trig-green-400 hover:underline"
          >
            All news →
          </Link>
        </div>
      )}
    </div>
  );
}
