"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { ApiProvider } from "./api";
import type { Command, IndustrialProvider, Mode, Workspace } from "./domain";
import { opportunityWorkspace } from "./purchase-opportunity";

type Visit = "inventory" | "evidence" | "offers" | "criteria";
const guideKey = "industrial.synthetic.guide.v2";
const isLoginRequired = (error: unknown) =>
  error instanceof Error && error.name === "IndustrialLoginRequired";
const readable = (error: unknown) =>
  error instanceof TypeError || (error instanceof DOMException && error.name === "TimeoutError")
    ? "Backend’e ulaşılamadı. Bağlantıyı kontrol edin."
    : error instanceof Error
      ? error.message
      : "İşlem tamamlanamadı.";

type State = {
  apiBase?: string;
  qaUrl?: string;
  mode: Mode;
  data: Workspace | null;
  error: string | null;
  busy: boolean;
  loading: boolean;
  needsLogin: boolean;
  separateApi: boolean;
  seen: Visit[];
  visit: (value: Visit) => void;
  run: (command: Command, flow?: "opportunity") => Promise<boolean>;
  flow?: "opportunity";
  refresh: () => Promise<void>;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  importFile: (file: File) => Promise<boolean>;
};
const Context = createContext<State | null>(null);

export function IndustrialWorkspace({
  mode,
  apiBase,
  qaUrl,
  requireLive = false,
  children,
}: {
  mode: Mode;
  apiBase?: string;
  qaUrl?: string;
  requireLive?: boolean;
  children: ReactNode;
}) {
  const [data, setData] = useState<Workspace | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [needsLogin, setNeedsLogin] = useState(false);
  const [seen, setSeen] = useState<Visit[]>([]);
  const visits = useRef<Visit[]>([]);
  const provider = useRef<IndustrialProvider | null>(null);
  const api = useRef<ApiProvider | null>(null);
  const current = useRef<Workspace | null>(null);
  const locked = useRef(false);

  const publish = useCallback((next: Workspace | null) => {
    current.current = next;
    setData(next);
  }, []);
  const showError = useCallback(
    (reason: unknown, clear = false) => {
      const mustLogin = isLoginRequired(reason);
      if (clear || mustLogin || (reason instanceof Error && reason.name === "WorkspaceAccessDenied"))
        publish(null);
      if (mustLogin) setNeedsLogin(true);
      setError(readable(reason));
    },
    [publish],
  );
  const visit = useCallback(
    (value: Visit) => {
      if (mode !== "mock" || visits.current.includes(value)) return;
      visits.current = [...visits.current, value];
      setSeen(visits.current);
      try {
        sessionStorage.setItem(guideKey, JSON.stringify(visits.current));
      } catch {}
    },
    [mode],
  );

  useEffect(() => {
    let mounted = true;
    async function connect() {
      try {
        const selected =
          mode === "mock"
            ? (await import("./mock/provider")).createMockProvider()
            : (await import("./api")).createApiProvider(apiBase, requireLive);
        if (!mounted) return;
        provider.current = selected;
        api.current = "signIn" in selected ? (selected as ApiProvider) : null;
        const workspace = await selected.load();
        if (!mounted) return;
        if (mode === "mock") {
          try {
            const list: unknown = JSON.parse(sessionStorage.getItem(guideKey) ?? "[]");
            if (Array.isArray(list)) {
              visits.current = list.filter((value) =>
                ["inventory", "evidence", "offers", "criteria"].includes(value),
              );
              setSeen(visits.current);
            }
          } catch {}
        }
        publish(workspace);
      } catch (reason) {
        if (mounted) showError(reason, true);
      } finally {
        if (mounted) setLoading(false);
      }
    }
    void connect();
    return () => {
      mounted = false;
      provider.current = api.current = null;
    };
  }, [mode, apiBase, requireLive, publish, showError]);

  const refresh = useCallback(async () => {
    if (!provider.current || locked.current) return;
    locked.current = true;
    setLoading(true);
    setError(null);
    try {
      publish(await provider.current.load());
      setNeedsLogin(false);
    } catch (reason) {
      showError(reason, true);
    } finally {
      locked.current = false;
      setLoading(false);
    }
  }, [publish, showError]);

  const perform = useCallback(
    async (operation: () => Promise<Workspace | null>) => {
      if (locked.current) return false;
      locked.current = true;
      setBusy(true);
      setError(null);
      try {
        const snapshot = await operation();
        publish(snapshot);
        setNeedsLogin(snapshot === null);
        return true;
      } catch (reason) {
        if (reason instanceof Error && reason.name === "ErpRejected" && api.current) {
          try {
            publish(await api.current.load());
          } catch (refreshError) {
            showError(refreshError, true);
            return false;
          }
        }
        showError(reason);
        return false;
      } finally {
        locked.current = false;
        setBusy(false);
      }
    },
    [publish, showError],
  );
  const run = useCallback(
    async (cmd: Command, flow?: "opportunity") => {
      const selected = provider.current;
      const revision = current.current?.revision;
      if (!selected || revision === undefined) return false;
      const success = await perform(() => selected.execute(cmd, revision, flow));
      if (success && cmd.type === "demo-reset") {
        visits.current = [];
        setSeen([]);
        try {
          sessionStorage.removeItem(guideKey);
        } catch {}
      }
      return success;
    },
    [perform],
  );
  const login = async (username: string, password: string) => {
    const client = api.current;
    if (client)
      await perform(async () => {
        await client.signIn(username, password);
        return client.load();
      });
  };
  const logout = async () => {
    const client = api.current;
    if (client)
      await perform(async () => {
        await client.signOut();
        return null;
      });
  };
  const importFile = async (file: File) => {
    const client = api.current;
    const revision = current.current?.revision;
    return !!client && revision !== undefined && perform(() => client.importFile(file, revision));
  };

  const liveCampaign = mode === "api" && data?.foundation?.dataset === "synthetic" ? data.rfq.id : undefined;
  const cursor = data?.rfq.cursor;
  useEffect(() => {
    if (!liveCampaign || cursor === undefined) return;
    let active = true;
    let stop: (()=>void) | undefined;
    void Promise.all([import("./api"),import("./campaign-events")]).then(([{endpoints},{subscribeCampaign}]) => {
      if (!active) return;
      const path = endpoints.campaigns + "/" + encodeURIComponent(liveCampaign);
      stop=subscribeCampaign(path,cursor,apiBase,async signal=>{
        if(!api.current)return;
        const next=await api.current.load();
        const prior=current.current;
        if(!signal.aborted && !locked.current && prior?.rfq.id===next.rfq.id &&
           prior.company.name===next.company.name && next.revision>=prior.revision &&
           (next.rfq.cursor??0)>=(prior.rfq.cursor??0))publish(next);
      },reason=>showError(reason,true),()=>locked.current);
    });
    return () => { active = false; stop?.(); };
  }, [apiBase, cursor, liveCampaign, publish, showError]);

  useEffect(() => {
    if (mode !== "mock" || data?.rfq.status !== "running") return;
    const interval = window.setInterval(() => void run({ type: "demo-step" }), 1400);
    return () => window.clearInterval(interval);
  }, [mode, data?.rfq.status, run]);

  useEffect(() => {
    if (mode !== "mock" || data?.opportunity?.rfq.status !== "running") return;
    const interval = window.setInterval(() => void run({ type: "demo-step" }, "opportunity"), 1600);
    return () => window.clearInterval(interval);
  }, [mode, data?.opportunity?.rfq.status, run]);

  return (
    <Context.Provider
      value={{
        mode,
        data,
        error,
        busy,
        loading,
        run,
        refresh,
        seen,
        visit,
        needsLogin,
        separateApi: !!apiBase,
        apiBase,
        qaUrl,
        login,
        logout,
        importFile,
      }}
    >
      {children}
    </Context.Provider>
  );
}
export function useIndustrial() {
  const value = useContext(Context);
  if (!value) throw new Error("Çalışma alanı bulunamadı.");
  return value;
}

export function OpportunityScope({ children, enabled }: { children: ReactNode; enabled: boolean }) {
  const state = useIndustrial();
  const run = state.run;
  const scopedRun = useCallback((command: Command) => run(command, "opportunity"), [run]);
  if (!enabled || state.mode !== "mock") return children;
  const data = state.data && opportunityWorkspace(state.data);
  if (state.data && !data) return <p>Bu alım fırsatı için henüz görüşme başlatılmadı.</p>;
  return <Context.Provider value={{ ...state, data: data ?? null, flow: "opportunity",
    run: scopedRun }}>{children}</Context.Provider>;
}
