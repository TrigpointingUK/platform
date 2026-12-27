import { useCallback, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { DEFAULT_CATEGORY_CODES } from "../lib/trigsPageParams";
import { useUserProfile } from "./useUserProfile";

// Category code (trig_category.code) to status ID (trig_category.sort_order)
const CATEGORY_CODE_TO_STATUS_ID: Record<string, number> = {
  PILLAR: 10,
  FBM: 20,
  SURVEY_MARK: 30,
  INTERSECTED: 40,
  ACTIVE: 50,
  OTHER: 60,
};

function toStatusIds(categoryCodes: readonly string[]): number[] {
  return categoryCodes
    .map((code) => CATEGORY_CODE_TO_STATUS_ID[code])
    .filter((id): id is number => id !== undefined);
}

/**
 * The trigpoint type filter on /trigs, /logs and /map.
 *
 * Until the user chooses, by changing the filter or through `statuses` in the
 * URL, it follows their "Default Trigpoint Types" preference, or pillars and
 * FBMs for guests and while the profile is loading.
 */
export function useStatusSelection() {
  const [searchParams] = useSearchParams();
  const { data: userProfile } = useUserProfile("me");
  const preferredCategories = userProfile?.prefs?.ui_prefs?.default_categories;

  const defaultStatuses = useMemo(() => {
    const preferred = toStatusIds(preferredCategories ?? []);
    return preferred.length > 0 ? preferred : toStatusIds(DEFAULT_CATEGORY_CODES);
  }, [preferredCategories]);

  // null until the user chooses
  const [chosenStatuses, setChosenStatuses] = useState<number[] | null>(() => {
    const statuses = searchParams.get("statuses");
    return statuses ? statuses.split(",").map(Number) : null;
  });

  const toggleStatus = useCallback(
    (statusId: number) => {
      setChosenStatuses((prev) => {
        const current = prev ?? defaultStatuses;
        return current.includes(statusId)
          ? current.filter((s) => s !== statusId)
          : [...current, statusId];
      });
    },
    [defaultStatuses],
  );

  return {
    selectedStatuses: chosenStatuses ?? defaultStatuses,
    /**
     * Value for `statuses` in the URL, or null to leave it out. Only a choice
     * is written: a default would be read back as one on the next visit.
     */
    statusesParam: chosenStatuses?.join(",") ?? null,
    toggleStatus,
    /** Choose these statuses, or pass null to go back to the default. */
    setStatuses: setChosenStatuses,
  };
}
