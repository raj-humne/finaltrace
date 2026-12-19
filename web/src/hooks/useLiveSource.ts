import { useQuery } from "@tanstack/react-query";

// Which logged-in accounts reported live endpoint activity for an employee.
// Plain fetch with the session cookie; refreshed on the same cadence as the queue.
export interface LiveReporter {
  account: string;
  events: number;
  files: number;
  blocked: number;
  last_ts: string;
  via: string[];
  devices: string[];
}

export function useLiveSource(userId: string | undefined) {
  return useQuery({
    queryKey: ["live-source", userId],
    queryFn: async (): Promise<LiveReporter[]> => {
      const r = await fetch(`/api/v1/live-demo/endpoint-sources?user_id=${encodeURIComponent(userId!)}`, {
        credentials: "include",
      });
      if (!r.ok) return [];
      return ((await r.json()) as { reporters: LiveReporter[] }).reporters;
    },
    enabled: !!userId,
    refetchInterval: 4_000,
    refetchIntervalInBackground: true,
  });
}
