import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useAuth0 } from "@auth0/auth0-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2 } from "lucide-react";
import toast from "react-hot-toast";

import AlertDialog from "../../components/ui/AlertDialog";
import Button from "../../components/ui/Button";
import Card from "../../components/ui/Card";
import Input from "../../components/ui/Input";
import Label from "../../components/ui/Label";
import Spinner from "../../components/ui/Spinner";
import Textarea from "../../components/ui/Textarea";
import NewsItemContent from "../../components/news/NewsItemContent";
import { useAdminAuth } from "../../hooks/useAdminAuth";
import { SITE_NEWS_KEY } from "../../hooks/useSiteNews";
import {
  createSiteNews,
  deleteSiteNews,
  fetchSiteNewsAdmin,
  requireAccessToken,
  updateSiteNews,
  type SiteNewsAdminItem,
  type SiteNewsInput,
} from "../../lib/api";
import { addDays, formatNewsDate, newsLinkKind, ukToday } from "../../lib/newsFormat";

const ADMIN_AUTH_PARAMS = {
  audience: import.meta.env.VITE_AUTH0_AUDIENCE as string | undefined,
  scope: "openid profile email api:write api:read-pii offline_access api:admin",
};

/** How long a new item is shown for, unless changed */
const DEFAULT_DAYS = 30;

const STATUS = {
  draft: { label: "Draft", className: "bg-gray-200 text-gray-800 dark:bg-gray-600 dark:text-gray-100" },
  scheduled: { label: "Scheduled", className: "bg-blue-100 text-blue-800 dark:bg-blue-900/50 dark:text-blue-200" },
  live: { label: "Live", className: "bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-200" },
  expired: { label: "Expired", className: "bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-200" },
};

// ============================================================================
// Form
// ============================================================================

interface NewsFormProps {
  /** The item to edit, or undefined for a new one */
  item?: SiteNewsAdminItem;
  isSaving: boolean;
  onSave: (data: SiteNewsInput) => void;
  onCancel: () => void;
}

function NewsForm({ item, isSaving, onSave, onCancel }: NewsFormProps) {
  const today = ukToday();
  const formRef = useRef<HTMLFormElement>(null);
  const [title, setTitle] = useState(item?.title ?? "");
  const [summary, setSummary] = useState(item?.summary ?? "");
  const [link, setLink] = useState(item?.link ?? "");
  const [isImportant, setIsImportant] = useState(item?.is_important ?? false);
  const [publishOn, setPublishOn] = useState(item?.publish_on ?? today);
  // Until it's changed, a new item's expiry date follows its publish date
  const [chosenExpiry, setChosenExpiry] = useState<string | undefined>(
    item ? (item.expires_on ?? "") : undefined
  );
  const expiresOn = chosenExpiry ?? (publishOn ? addDays(publishOn, DEFAULT_DAYS) : "");
  const isPublished = item !== undefined && !item.is_draft;

  const save = (isDraft: boolean) => {
    if (!formRef.current?.reportValidity()) return;
    if (!title.trim() || !summary.trim()) {
      toast.error("Title and summary are required");
      return;
    }
    if (link.trim() && !newsLinkKind(link.trim())) {
      toast.error("The link must start with https:// or, for a page on this site, /");
      return;
    }
    onSave({
      title: title.trim(),
      summary: summary.trim(),
      link: link.trim() || null,
      is_important: isImportant,
      is_draft: isDraft,
      publish_on: publishOn,
      expires_on: expiresOn || null,
    });
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    save(false);
  };

  return (
    <Card className="mb-6">
      <h2 className="text-xl font-semibold text-gray-800 dark:text-gray-100 mb-4">
        {item ? "Edit news item" : "New news item"}
      </h2>
      <form ref={formRef} onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-1">
          <Label htmlFor="news-title" required>Title</Label>
          <Input
            id="news-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            maxLength={80}
            required
          />
          <p className="text-xs text-gray-500 dark:text-gray-400">{title.length}/80</p>
        </div>

        <div className="space-y-1">
          <Label htmlFor="news-summary" required>Summary</Label>
          <Textarea
            id="news-summary"
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            rows={4}
            maxLength={500}
            required
          />
          <p className="text-xs text-gray-500 dark:text-gray-400">{summary.length}/500</p>
        </div>

        <div className="space-y-1">
          <Label htmlFor="news-link">Link</Label>
          <Input
            id="news-link"
            value={link}
            onChange={(e) => setLink(e.target.value)}
            maxLength={500}
            inputMode="url"
            autoCapitalize="none"
            placeholder="https://… or /map"
          />
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Optional. Shown as “Read more”.
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div className="space-y-1">
            <Label htmlFor="news-publish-on" required>Publish on</Label>
            <Input
              id="news-publish-on"
              type="date"
              value={publishOn}
              onChange={(e) => setPublishOn(e.target.value)}
              required
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="news-expires-on">Last day shown</Label>
            <Input
              id="news-expires-on"
              type="date"
              value={expiresOn}
              min={publishOn}
              onChange={(e) => setChosenExpiry(e.target.value)}
            />
            <p className="text-xs text-gray-500 dark:text-gray-400">
              Leave blank to show it until dismissed.
            </p>
          </div>
        </div>

        <label className="flex items-start gap-2 text-sm text-gray-700 dark:text-gray-300">
          <input
            type="checkbox"
            checked={isImportant}
            onChange={(e) => setIsImportant(e.target.checked)}
            className="mt-0.5 h-4 w-4 accent-trig-green-600"
          />
          <span>
            <span className="font-medium">Important</span>: also show at the top of the home page
          </span>
        </label>

        <div>
          <h3 className="text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Preview</h3>
          <div
            data-testid="news-preview"
            className={`rounded-lg border-l-4 px-3 py-2 ${
              isImportant
                ? "border-amber-500 bg-amber-50 dark:bg-amber-900/20"
                : "border-trig-green-600 bg-gray-50 dark:bg-gray-700/50"
            }`}
          >
            <NewsItemContent
              item={{
                title: title || "Title",
                summary: summary || "Summary",
                link: link.trim(),
                publish_on: publishOn || today,
              }}
            />
          </div>
        </div>

        <div className="flex flex-wrap gap-3">
          <Button type="submit" disabled={isSaving}>
            {isPublished ? "Save changes" : publishOn > today ? "Schedule" : "Publish"}
          </Button>
          <Button variant="secondary" onClick={() => save(true)} disabled={isSaving}>
            {isPublished ? "Change to draft" : "Save draft"}
          </Button>
          <Button variant="ghost" onClick={onCancel} disabled={isSaving}>
            Cancel
          </Button>
        </div>
        {isPublished && (
          <p className="text-xs text-gray-500 dark:text-gray-400">
            Anyone who has dismissed this won’t see it again. To tell them about a change, post
            a new item.
          </p>
        )}
      </form>
    </Card>
  );
}

// ============================================================================
// Page
// ============================================================================

export default function NewsAdmin() {
  const { getAccessTokenSilently } = useAuth0();
  const { hasAdminRole, hasAdminScope } = useAdminAuth();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<SiteNewsAdminItem | "new" | null>(null);
  const [deleting, setDeleting] = useState<SiteNewsAdminItem | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  const getToken = () =>
    requireAccessToken(getAccessTokenSilently, { authorizationParams: { ...ADMIN_AUTH_PARAMS } });

  const { data: news, error, refetch } = useQuery({
    queryKey: [...SITE_NEWS_KEY, "admin"],
    enabled: hasAdminRole && hasAdminScope === true,
    queryFn: async () => fetchSiteNewsAdmin(await getToken()),
    staleTime: 0,
  });

  const change = async (action: (token: string) => Promise<unknown>, success: string) => {
    setIsSaving(true);
    try {
      await action(await getToken());
      toast.success(success);
      setEditing(null);
      // Refreshes this list, the header's bell and the stored copy of the news
      await queryClient.invalidateQueries({ queryKey: SITE_NEWS_KEY });
    } catch (err) {
      console.error("Error changing news:", err);
      toast.error(err instanceof Error ? err.message : "Failed to save");
    } finally {
      setIsSaving(false);
    }
  };

  const handleSave = (data: SiteNewsInput) => {
    const item = editing === "new" ? undefined : editing;
    return change(
      (token) => (item ? updateSiteNews(item.id, data, token) : createSiteNews(data, token)),
      data.is_draft ? "Draft saved" : item && !item.is_draft ? "Changes saved" : "News published"
    );
  };

  const title = <title>Site News Admin | TrigpointingUK</title>;

  if (!hasAdminRole) {
    return (
      <>
        {title}
        <Card className="max-w-3xl mx-auto text-center">
          <h1 className="text-2xl font-bold text-gray-800 dark:text-gray-100 my-4">Access Denied</h1>
          <p className="text-gray-600 dark:text-gray-400 mb-4">
            You do not have permission to access this page.
          </p>
        </Card>
      </>
    );
  }

  return (
    <>
      {title}
      <div className="max-w-3xl mx-auto">
        <div className="flex items-center justify-between gap-4 mb-6">
          <div>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100">Site News</h1>
            <Link
              to="/admin"
              className="text-sm text-trig-green-600 dark:text-trig-green-400 hover:underline"
            >
              ← Back to Admin
            </Link>
          </div>
          {!editing && news && (
            <Button onClick={() => setEditing("new")} className="flex items-center">
              <Plus className="w-4 h-4 mr-2" />
              Add news
            </Button>
          )}
        </div>

        {editing && (
          <NewsForm
            key={editing === "new" ? "new" : editing.id}
            item={editing === "new" ? undefined : editing}
            isSaving={isSaving}
            onSave={handleSave}
            onCancel={() => setEditing(null)}
          />
        )}

        <Card>
          {news ? (
            news.length === 0 ? (
              <p className="py-6 text-center text-gray-500 dark:text-gray-400">No news yet.</p>
            ) : (
              <ul className="divide-y divide-gray-200 dark:divide-gray-600">
                {news.map((item) => (
                  <li key={item.id} className="flex items-start gap-3 py-3">
                    <div className="min-w-0 flex-1 break-words">
                      <div className="font-semibold text-gray-900 dark:text-gray-100">{item.title}</div>
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 mt-1 text-xs text-gray-500 dark:text-gray-400">
                        <span className={`px-2 py-0.5 rounded-full font-medium ${STATUS[item.status].className}`}>
                          {STATUS[item.status].label}
                        </span>
                        {item.is_important && <span className="font-medium">Important</span>}
                        <span>
                          {formatNewsDate(item.publish_on)}
                          {item.expires_on ? ` to ${formatNewsDate(item.expires_on)}` : ", no expiry"}
                        </span>
                      </div>
                    </div>
                    <div className="flex">
                      <button
                        type="button"
                        onClick={() => {
                          setEditing(item);
                          window.scrollTo({ top: 0 });
                        }}
                        aria-label={`Edit "${item.title}"`}
                        className="p-2 rounded-md text-gray-500 dark:text-gray-400 hover:text-trig-green-600 hover:bg-trig-green-50 dark:hover:bg-trig-green-900/30"
                      >
                        <Pencil className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setDeleting(item)}
                        aria-label={`Delete "${item.title}"`}
                        className="p-2 rounded-md text-gray-500 dark:text-gray-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-900/30"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )
          ) : error ? (
            <div className="py-6 text-center">
              <p className="text-red-600 dark:text-red-400 mb-4">{error.message}</p>
              <Button onClick={() => refetch()}>Retry</Button>
            </div>
          ) : (
            <div className="flex justify-center py-8">
              <Spinner size="lg" />
            </div>
          )}
        </Card>

        <AlertDialog
          open={deleting !== null}
          onOpenChange={(open) => !open && setDeleting(null)}
          title="Delete news item"
          description={`Delete "${deleting?.title}"? It will also go from the news archive. This can't be undone.`}
          confirmText="Delete"
          variant="danger"
          onConfirm={() =>
            deleting && change((token) => deleteSiteNews(deleting.id, token), "News deleted")
          }
        />
      </div>
    </>
  );
}
