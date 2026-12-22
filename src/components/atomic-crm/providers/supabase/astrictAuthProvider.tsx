import { HttpError, type AuthProvider } from "ra-core";
import { canAccess } from "../commons/canAccess";

export async function astrictRequest<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { Accept: "application/json", ...init?.headers },
    credentials: "same-origin",
  });
  if (!response.ok) {
    const message = await response.json().catch(() => ({}));
    throw new HttpError(
      message.message || "Astrict access required",
      response.status,
    );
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

const SALE_CACHE_MS = 60_000;
const SIGN_IN_RETRY_MS = 30_000;
const LAST_SIGN_IN_KEY = "astrict-last-sign-in";

let cachedSale: { promise: Promise<Identity>; expiresAt: number } | undefined;
let isAccessDenied = false;

export const clearSaleCache = (): void => {
  cachedSale = undefined;
};

/**
 * React-admin asks for the identity on every navigation, for every permission
 * check, one after the other. Share one request between them. The server still
 * checks the access of every data request.
 */
const getSale = (): Promise<Identity> => {
  if (cachedSale && cachedSale.expiresAt > Date.now()) {
    return cachedSale.promise;
  }
  const promise = astrictRequest<Identity>("/api/me");
  const entry = { promise, expiresAt: Date.now() + SALE_CACHE_MS };
  cachedSale = entry;
  promise.catch(() => {
    if (cachedSale === entry) clearSaleCache();
  });
  return promise;
};

/**
 * Reload the page, so that the Astrict gateway sends the user to its sign-in.
 * Returns false when that was just tried, to avoid a reload loop.
 */
const signInAgain = (): boolean => {
  const lastSignIn = Number(sessionStorage.getItem(LAST_SIGN_IN_KEY) ?? 0);
  if (Date.now() - lastSignIn < SIGN_IN_RETRY_MS) return false;
  sessionStorage.setItem(LAST_SIGN_IN_KEY, String(Date.now()));
  window.location.reload();
  return true;
};

// Keeps react-admin waiting while the browser leaves the page
const waitForReload = () => new Promise<never>(() => {});

export const astrictAuthProvider: AuthProvider = {
  login: async () => {
    window.location.assign("/");
  },
  logout: async () => {
    clearSaleCache();
    // Show the access page instead of leaving for the console
    if (isAccessDenied) return "/login";
    window.location.assign("https://console.astrict.dev");
    return false;
  },
  checkAuth: async () => {
    try {
      await getSale();
      isAccessDenied = false;
    } catch (error: unknown) {
      const status = error instanceof HttpError ? error.status : undefined;
      if (status === 401 && signInAgain()) return waitForReload();
      if (status === 401 || status === 403) {
        isAccessDenied = true;
        throw error;
      }
      // A network or server failure does not mean that the user is signed out
      console.error("checkAuth.error", error);
    }
  },
  checkError: async (error) => {
    if (error.status !== 401) return;
    clearSaleCache();
    if (signInAgain()) return waitForReload();
  },
  getIdentity: async () => {
    const sale = await getSale();
    return {
      id: sale.id,
      fullName: [sale.first_name, sale.last_name].join(" "),
      avatar: sale.avatar?.src,
    };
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
        <p>
          Sign in through Astrict to open your CRM. If your CRM access was
          disabled, contact your administrator.
        </p>
        <a className="underline" href="/">
          Try again
        </a>
      </div>
    </main>
  );
}
