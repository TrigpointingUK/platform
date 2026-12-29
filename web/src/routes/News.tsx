import { Link } from "react-router-dom";
import { useAuth0 } from "@auth0/auth0-react";
import { useQuery } from "@tanstack/react-query";
import Card from "../components/ui/Card";
import Spinner from "../components/ui/Spinner";
import NewsItemContent from "../components/news/NewsItemContent";
import { useCanonical } from "../hooks/useCanonical";
import { SITE_NEWS_KEY } from "../hooks/useSiteNews";
import { fetchSiteNews } from "../lib/api";

/** Everything ever published, including items that have expired or been dismissed. */
export default function News() {
  useCanonical("/news");
  const { user } = useAuth0();
  const roles = (user?.["https://trigpointing.uk/roles"] as string[]) || [];
  const { data: news, isError } = useQuery({
    queryKey: [...SITE_NEWS_KEY, "archive"],
    queryFn: () => fetchSiteNews(true),
  });

  return (
    <>
      <title>Site News | TrigpointingUK</title>
      <div className="max-w-3xl mx-auto">
        <Card>
          <div className="flex items-center justify-between gap-4 mb-4">
            <h1 className="text-2xl font-bold text-gray-800 dark:text-gray-100">Site News</h1>
            {roles.includes("api-admin") && (
              <Link
                to="/admin/news"
                className="text-sm text-trig-green-600 dark:text-trig-green-400 hover:underline"
              >
                Manage news →
              </Link>
            )}
          </div>

          {isError ? (
            <p className="text-red-600 dark:text-red-400">Failed to load news</p>
          ) : !news ? (
            <div className="flex justify-center py-8">
              <Spinner size="lg" />
            </div>
          ) : news.length === 0 ? (
            <p className="text-gray-600 dark:text-gray-400">No news yet.</p>
          ) : (
            <ul className="space-y-4">
              {news.map((item) => (
                <li key={item.id} className="border-l-4 border-trig-green-600 pl-4">
                  <NewsItemContent item={item} />
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
