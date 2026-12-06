"use client";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import Link from "next/link";
import { motion, useReducedMotion } from "motion/react";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { useIndustrial } from "../context";
import type { Workspace } from "../domain";
import { href, opportunityHref, type Screen } from "../navigation";

export function Action({
  primary = false,
  children,
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { primary?: boolean }) {
  return (
    <button type="button" className={["ix-button", primary ? "primary" : "", className].join(" ")} {...props}>
      {children}
    </button>
  );
}
export function Go({
  to,
  children,
  primary = false,
}: {
  to: Screen;
  children: ReactNode;
  primary?: boolean;
}) {
  const { flow } = useIndustrial();
  const target = flow === "opportunity" && (to === "sourcing" || to === "offers" || to === "documents")
    ? opportunityHref(to) : href(to);
  return (
    <Link className={"ix-button " + (primary ? "primary" : "")} href={target}>
      {children}
    </Link>
  );
}
export function PageHead({ label, title, sub }: { label: string; title: string; sub?: string }) {
  return (
    <header className="ix-heading">
      <div className="ix-label">{label}</div>
      <h1>{title}</h1>
      {sub && <p>{sub}</p>}
    </header>
  );
}
export function Panel({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={"ix-panel " + className}>{children}</section>;
}
export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: string }) {
  return <span className={"ix-badge " + tone}>{children}</span>;
}
export function Grid({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="ix-grid">
      {items.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}
export function Modal({
  title,
  label,
  children,
  onClose,
  drawer = false,
}: {
  title: string;
  label?: string;
  children: ReactNode;
  onClose: () => void;
  drawer?: boolean;
}) {
  const { error } = useIndustrial();
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent showCloseButton={false} className={"industrial-dialog " + (drawer ? "drawer" : "")}>
        <div className="ix-dialog-head">
          <div>
            {label && <div className="ix-label">{label}</div>}
            <DialogTitle>{title}</DialogTitle>
          </div>
          <Action aria-label="Kapat" onClick={onClose}>
            ×
          </Action>
        </div>
        <DialogDescription className="sr-only">{title}</DialogDescription>
        {error && (
          <p className="ix-notice warning" role="alert">
            {error}
          </p>
        )}
        {children}
      </DialogContent>
    </Dialog>
  );
}
export function IndustrialSignIn() {
  const { login, error, busy } = useIndustrial();
  return (
    <Panel>
      <h2>Endüstriyel oturum açın</h2>
      <form
        className="ix-access-form"
        aria-label="Endüstriyel oturum"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          void login(String(data.get("username")), String(data.get("password")));
        }}
      >
        <label>
          Kullanıcı adı
          <input name="username" autoComplete="username" required maxLength={80} />
        </label>
        <label>
          Parola
          <input name="password" type="password" autoComplete="current-password" required maxLength={72} />
        </label>
        {error && error !== "Endüstriyel oturum açın." && <p role="alert">{error}</p>}
        <Action type="submit" primary disabled={busy}>
          Oturum aç
        </Action>
      </form>
    </Panel>
  );
}
export function WorkspaceScreen({ children }: { children: (w: Workspace) => ReactNode }) {
  const { data, loading, error, refresh } = useIndustrial();
  const reduced = useReducedMotion();
  if (!data)
    return (
      <Panel>
        <h2>{loading ? "Çalışma alanı açılıyor" : "Çalışma alanı kullanılamıyor"}</h2>
        {!loading && (
          <>
            <p role="status">{error}</p>
            <Action onClick={() => void refresh()}>Yenile</Action>
          </>
        )}
      </Panel>
    );
  return (
    <motion.div
      className="ix-page"
      initial={reduced ? false : { opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18 }}
    >
      {children(data)}
    </motion.div>
  );
}
