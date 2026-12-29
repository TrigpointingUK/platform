import { useQuery } from "@tanstack/react-query";
import type { AreaGroup } from "./useAreasContaining";

interface TrigAreasResponse {
  trig_id: number;
  groups: AreaGroup[];
  total_areas: number;
}

/** Areas a trigpoint is in. Nothing is fetched until `enabled` is true. */
export function useTrigAreas(trigId: number, enabled: boolean) {
  return useQuery<TrigAreasResponse>({
    queryKey: ["trig", trigId, "areas"],
    queryFn: async () => {
      const apiBase = import.meta.env.VITE_API_BASE as string;
      const response = await fetch(`${apiBase}/v1/trigs/${trigId}/areas`);
      if (!response.ok) {
        throw new Error("Failed to fetch trig areas");
      }
      return response.json();
    },
    enabled,
    staleTime: 24 * 60 * 60 * 1000, // 24 hours - areas don't change often
  });
}
