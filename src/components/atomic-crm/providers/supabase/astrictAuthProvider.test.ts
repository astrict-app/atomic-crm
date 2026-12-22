import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { astrictAuthProvider, clearSaleCache } from "./astrictAuthProvider";

const sale = {
  id: 1,
  first_name: "Ada",
  last_name: "Lovelace",
  administrator: false,
};

const respondWith = (status: number, body: unknown) =>
  vi
    .spyOn(window, "fetch")
    .mockImplementation(
      async () => new Response(JSON.stringify(body), { status }),
    );

describe("astrictAuthProvider", () => {
  beforeEach(() => {
    clearSaleCache();
    // A sign-in was just tried, so a 401 must not reload the test page
    sessionStorage.setItem("astrict-last-sign-in", String(Date.now()));
  });

  afterEach(() => {
    vi.restoreAllMocks();
    sessionStorage.clear();
  });

  it("shares one identity request between all the checks of a page", async () => {
    const fetch = respondWith(200, sale);

    await astrictAuthProvider.checkAuth({});
    const identity = await astrictAuthProvider.getIdentity!();
    const access = await Promise.all(
      ["contacts", "deals", "sales"].map((resource) =>
        astrictAuthProvider.canAccess!({ resource, action: "list" }),
      ),
    );

    expect(fetch).toHaveBeenCalledTimes(1);
    expect(identity.fullName).toBe("Ada Lovelace");
    expect(access).toEqual([true, true, false]);
  });

  it("reads the new identity after the profile changed", async () => {
    respondWith(200, sale);
    await astrictAuthProvider.getIdentity!();

    vi.restoreAllMocks();
    respondWith(200, { ...sale, first_name: "Grace" });
    clearSaleCache();

    const identity = await astrictAuthProvider.getIdentity!();
    expect(identity.fullName).toBe("Grace Lovelace");
  });

  it("keeps the user signed in when the server is briefly unavailable", async () => {
    respondWith(503, { message: "Unavailable" });
    vi.spyOn(console, "error").mockImplementation(() => {});

    await expect(astrictAuthProvider.checkAuth({})).resolves.toBeUndefined();
  });

  it("asks again after a failed identity request", async () => {
    respondWith(503, {});
    await expect(astrictAuthProvider.getIdentity!()).rejects.toThrow();

    vi.restoreAllMocks();
    respondWith(200, sale);
    await expect(astrictAuthProvider.getIdentity!()).resolves.toMatchObject({
      id: 1,
    });
  });

  it.each([401, 403])(
    "shows the access page when sign-in does not help (%i)",
    async (status) => {
      respondWith(status, { message: "CRM access disabled" });

      await expect(astrictAuthProvider.checkAuth({})).rejects.toThrow(
        "CRM access disabled",
      );
      await expect(astrictAuthProvider.logout({})).resolves.toBe("/login");
    },
  );
});
