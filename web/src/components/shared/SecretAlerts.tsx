import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ShieldAlert, X } from "lucide-react";

interface SecretAlert {
  id: number;
  at: string;
  account: string;
  user_id: string;
  files: string[];
  count: number;
  via: string;
  site: string;
}

const SEEN_KEY = "st-alerts-seen";
const VIA: Record<string, string> = { extension: "browser upload", portal: "portal share", smtp: "email" };

function readSeen(): number {
  try {
    return Number(localStorage.getItem(SEEN_KEY) ?? 0);
  } catch {
    return 0;
  }
}

/** Red alert on every admin page when an exit blocks a secret file. */
export function SecretAlerts() {
  const [seen, setSeen] = useState(readSeen);
  const { data } = useQuery({
    queryKey: ["secret-alerts"],
    queryFn: async (): Promise<SecretAlert[]> => {
      const r = await fetch("/api/v1/live-demo/alerts", { credentials: "include" });
      if (!r.ok) return [];
      return ((await r.json()) as { alerts: SecretAlert[] }).alerts;
    },
    refetchInterval: 4_000,
    refetchIntervalInBackground: true,
  });

  const fresh = (data ?? []).filter((a) => a.id > seen);
  if (fresh.length === 0) return null;

  function dismiss() {
    const top = fresh[0].id;
    setSeen(top);
    try {
      localStorage.setItem(SEEN_KEY, String(top));
    } catch {
      /* dismissal just won't survive a reload */
    }
  }

  return (
    <div role="alert" className="fixed bottom-4 right-4 z-50 w-[min(420px,calc(100vw-2rem))] rounded-xl border border-rose-500/60 bg-rose-950/95 p-4 text-sm text-rose-50 shadow-xl">
      <div className="flex items-start gap-3">
        <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-rose-300" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="font-semibold">Secret file blocked{fresh.length > 1 ? ` (${fresh.length} attempts)` : ""}</p>
          <ul className="mt-2 flex flex-col gap-2">
            {fresh.slice(0, 3).map((a) => (
              <li key={a.id} className="break-words">
                <strong>{a.user_id}</strong> ({a.account}) tried to send{" "}
                <strong>{a.files[0]}</strong>
                {a.count > 1 ? ` and ${a.count - 1} more` : ""} by {VIA[a.via] ?? a.via}
                {a.site ? ` to ${a.site}` : ""}, {new Date(a.at).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" })}.
              </li>
            ))}
          </ul>
        </div>
        <button type="button" onClick={dismiss} aria-label="Dismiss alerts" className="rounded-md p-1 text-rose-200 hover:text-white focus-visible:outline-2 focus-visible:outline-rose-200">
          <X className="h-4 w-4" aria-hidden />
        </button>
      </div>
    </div>
  );
}
