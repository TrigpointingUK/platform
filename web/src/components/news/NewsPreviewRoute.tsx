import { Outlet } from "react-router-dom";
import { useNewsPreview } from "../../hooks/useNewsPreview";
import NotFound from "../../routes/NotFound";
import Spinner from "../ui/Spinner";

/** Hides the new news pages from everyone not on the trial. */
export default function NewsPreviewRoute() {
  const { enabled, isLoading } = useNewsPreview();

  if (isLoading) {
    return (
      <div className="flex justify-center py-24">
        <Spinner size="lg" />
      </div>
    );
  }
  return enabled ? <Outlet /> : <NotFound />;
}
