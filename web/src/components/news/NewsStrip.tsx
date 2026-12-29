import { Megaphone } from "lucide-react";
import { useSiteNews } from "../../hooks/useSiteNews";
import DismissNewsButton from "./DismissNewsButton";
import NewsItemContent from "./NewsItemContent";

/** Important news the visitor hasn't dismissed, for the top of the home page. */
export default function NewsStrip() {
  const { unread, dismiss } = useSiteNews();
  const important = unread.filter((item) => item.is_important);

  if (important.length === 0) return null;

  return (
    <section aria-label="Important news" className="mb-6 space-y-2">
      {important.map((item) => (
        <div
          key={item.id}
          className="flex gap-3 rounded-lg border-l-4 border-amber-500 bg-amber-50 dark:bg-amber-900/20 px-3 py-2 shadow-sm"
        >
          <Megaphone
            className="h-5 w-5 mt-0.5 flex-shrink-0 text-amber-600 dark:text-amber-400"
            aria-hidden="true"
          />
          <NewsItemContent item={item} />
          <DismissNewsButton title={item.title} onClick={() => dismiss([item.id])} />
        </div>
      ))}
    </section>
  );
}
