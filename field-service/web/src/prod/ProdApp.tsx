/** Production composition. There is no sign-in page here: visitors see the public totals. An admin
 * signs in at /admin in the core app; its token (shared through localStorage) opens the full field
 * screens, each still limited by the member's scope. */
import { useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { SessionContext, type Session } from "@/lib/session";
import { FieldRoutes } from "@/field/routes";
import { ProdShell } from "./ProdShell";
import { PublicOverview } from "./PublicOverview";
import { fetchConfig, getToken, pickAc, setToken, type SiteConfig } from "./site";

interface Me {
  user: { user_id: string; display_name: string; role: string };
  ac: { ac_number: number; name_hi: string; name_en: string };
  member: { member_id: string; display_name: string; is_principal: boolean; is_coordinator: boolean;
    finance_scope: Session["financeScope"] } | null;
}

type State =
  | { kind: "loading" }
  | { kind: "failed"; message: string }
  | { kind: "public"; config: SiteConfig; ac: number }
  | { kind: "admin"; config: SiteConfig; session: Session };

async function sessionFor(token: string, ac: number): Promise<Session | null> {
  const r = await fetch(`/acs/${ac}/field/me`, { headers: { Authorization: `Bearer ${token}` } });
  if (r.status === 401) return null;
  if (!r.ok) throw new Error(`me ${r.status}`);
  const me = (await r.json()) as Me;
  return {
    token, acNumber: me.ac.ac_number, acName: { name_hi: me.ac.name_hi, name_en: me.ac.name_en },
    userId: me.user.user_id, userName: me.member?.display_name ?? me.user.display_name, role: me.user.role,
    financeScope: me.member?.finance_scope ?? null, memberId: me.member?.member_id ?? null,
    isPrincipal: !!me.member?.is_principal, isCoordinator: !!me.member?.is_coordinator,
  };
}

export function ProdApp() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const config = await fetchConfig();
        const ac = pickAc(config);
        if (ac === null) throw new Error(t("prod.no_ac"));
        // A stored admin token opens the full screens; an expired or missing one leaves the public totals.
        const token = getToken();
        const session = token ? await sessionFor(token, ac) : null;
        if (token && !session) setToken(null);
        if (!session) {
          if (live) setState({ kind: "public", config, ac });
          return;
        }
        qc.clear();
        if (live) setState({ kind: "admin", config, session });
      } catch (e) {
        if (live) setState({ kind: "failed", message: e instanceof Error ? e.message : String(e) });
      }
    })();
    return () => { live = false; };
  }, [qc, t]);

  if (state.kind === "loading") return <p className="p-4">{t("prod.loading")}</p>;
  if (state.kind === "failed") {
    return (
      <ProdShell session={null}>
        <p role="alert">{state.message}</p>
      </ProdShell>
    );
  }
  if (state.kind === "public") {
    return (
      <ProdShell session={null}>
        <Routes>
          <Route path="/field" element={<PublicOverview acNumber={state.ac} />} />
          <Route path="*" element={<Navigate to="/field" replace />} />
        </Routes>
      </ProdShell>
    );
  }
  return (
    <SessionContext.Provider value={state.session}>
      <ProdShell session={state.session}>
        <FieldRoutes />
      </ProdShell>
    </SessionContext.Provider>
  );
}
