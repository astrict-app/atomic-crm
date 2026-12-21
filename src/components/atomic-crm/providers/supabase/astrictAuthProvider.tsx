import { HttpError, type AuthProvider } from "ra-core";
import { canAccess } from "../commons/canAccess";

export async function astrictRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { ...init, headers: { Accept: "application/json", ...init?.headers }, credentials: "same-origin" });
  if (!response.ok) {
    const message = await response.json().catch(() => ({}));
    throw new HttpError(message.message || "Astrict access required", response.status);
  }
  return response.json();
}

type Identity = {
  id: number;
  first_name: string;
  last_name: string;
  avatar?: { src: string };
  administrator: boolean;
};

const getSale = () => astrictRequest<Identity>("/api/me");

export const astrictAuthProvider: AuthProvider = {
  login: async () => { window.location.assign("/"); },
  logout: async () => { window.location.assign("https://console.astrict.dev"); return false; },
  checkAuth: async () => { await getSale(); },
  checkError: async (error) => {
    if (error.status === 401) window.location.assign("/");
  },
  getIdentity: async () => {
    const sale = await getSale();
    return { id: sale.id, fullName: [sale.first_name, sale.last_name].join(" "), avatar: sale.avatar?.src };
  },
  canAccess: async (params) => {
    const sale = await getSale();
    return canAccess(sale.administrator ? "admin" : "user", params);
  },
};

export function AstrictAccessPage() {
  return (
    <main className="flex min-h-screen items-center justify-center p-8">
      <div className="max-w-sm space-y-4">
        <h1 className="text-xl font-semibold">Atomic CRM</h1>
        <p>Sign in through Astrict to open your CRM. If your CRM access was disabled, contact your administrator.</p>
        <a className="underline" href="/">Try again</a>
      </div>
    </main>
  );
}
