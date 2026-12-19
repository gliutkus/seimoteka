import type { ReactNode } from "react";
import { AccountButton } from "./account";
import { LanguageSwitch, useLang } from "./i18n";

export default function SiteHeader({ children, heading = false }: { children?: ReactNode; heading?: boolean }) {
  const { t } = useLang();
  const Title = heading ? "h1" : "div";
  return (
    <header className="site-header">
      <Title>
        <a href="/" className="site-brand">
          <span className="vote-mark" aria-hidden="true" />
          {t.text.title}
        </a>
      </Title>
      {children && <nav>{children}</nav>}
      <div className="site-actions">
        <LanguageSwitch />
        <AccountButton />
      </div>
    </header>
  );
}
