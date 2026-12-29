import { Link } from "react-router-dom";
import type { SiteNewsItem } from "../../lib/api";
import { formatNewsDate, newsLinkKind } from "../../lib/newsFormat";

interface NewsItemContentProps {
  item: Pick<SiteNewsItem, "title" | "summary" | "link" | "publish_on">;
  /** Called when the visitor follows the item's link */
  onFollowLink?: () => void;
}

const LINK_CLASS =
  "text-sm text-trig-green-600 dark:text-trig-green-400 hover:underline mt-1 inline-block";

/** A news item's text, as shown everywhere that news appears. */
export default function NewsItemContent({ item, onFollowLink }: NewsItemContentProps) {
  const linkKind = item.link ? newsLinkKind(item.link) : null;

  return (
    <div className="min-w-0 flex-1 break-words">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <h3 className="font-semibold text-gray-800 dark:text-gray-100">{item.title}</h3>
        <time
          dateTime={item.publish_on}
          className="text-xs text-gray-500 dark:text-gray-400 whitespace-nowrap"
        >
          {formatNewsDate(item.publish_on)}
        </time>
      </div>
      <p className="text-sm text-gray-600 dark:text-gray-300 mt-0.5 whitespace-pre-line">
        {item.summary}
      </p>
      {item.link && linkKind === "site" && (
        <Link to={item.link} onClick={onFollowLink} className={LINK_CLASS}>
          Read more →
        </Link>
      )}
      {item.link && linkKind === "web" && (
        <a href={item.link} onClick={onFollowLink} className={LINK_CLASS}>
          Read more →
        </a>
      )}
    </div>
  );
}
