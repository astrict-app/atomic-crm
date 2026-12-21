import type { SupabaseClient } from "@supabase/supabase-js";
import { createClient } from "@supabase/supabase-js";
import { config } from "../../root/config";

let supabaseClient: SupabaseClient | null = null;

export const getSupabaseClient = () => {
  if (!supabaseClient) {
    supabaseClient = createClient(
      config.supabaseUrl!,
      config.supabasePublishableKey!,
      {
        auth: { persistSession: false, autoRefreshToken: false, detectSessionInUrl: false },
        global: {
          fetch: (input, init) => {
            const headers = new Headers(init?.headers);
            headers.delete("Authorization");
            headers.delete("apikey");
            return fetch(input, { ...init, headers, credentials: "same-origin" });
          },
        },
      },
    );
  }
  return supabaseClient;
};
