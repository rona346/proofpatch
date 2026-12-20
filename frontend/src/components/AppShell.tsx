import { useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";

import { useTheme } from "../theme/ThemeProvider";
import { useAuth } from "../auth/AuthProvider";

type AppShellProps = {
  children: ReactNode;
};

const navigation = [
  { label: "New intake", to: "/" },
  { label: "Investigations", to: "/investigations" },
  { label: "Settings", to: "/settings" },
];

export function AppShell({ children }: AppShellProps) {
  const { theme, toggleTheme } = useTheme();
  const { signOut } = useAuth();
  const [isMobileNavOpen, setIsMobileNavOpen] = useState(false);

  return (
    <div className="app-shell">
      <div className="mx-auto grid min-h-screen max-w-screen-2xl grid-cols-1 lg:grid-cols-[16rem_1fr]">
        <aside className="app-sidebar border-b px-5 py-5 sm:px-6 sm:py-7 lg:border-r lg:border-b-0">
          <div className="flex items-center justify-between gap-4">
            <Link className="inline-flex items-center gap-3" to="/">
              <span className="brand-mark">P</span>
            <span>
                <span className="brand-name block">ProofPatch</span>
                <span className="brand-tagline block">Find. Prove. Ship.</span>
            </span>
            </Link>
            <div className="flex items-center gap-2 lg:hidden">
              <button aria-expanded={isMobileNavOpen} aria-controls="primary-navigation" aria-label="Toggle navigation menu" className="theme-toggle px-2.5 py-2" onClick={() => setIsMobileNavOpen((open) => !open)} type="button"><span aria-hidden="true">{isMobileNavOpen ? "×" : "☰"}</span><span className="sr-only">{isMobileNavOpen ? "Close" : "Open"} navigation menu</span></button>
              <button aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`} className="theme-toggle px-2.5 py-2" onClick={toggleTheme} type="button"><span aria-hidden="true">{theme === "light" ? "◐" : "☼"}</span><span className="sr-only">{theme === "light" ? "Dark" : "Light"} mode</span></button>
            </div>
          </div>

          <nav aria-label="Primary navigation" className={`app-nav mt-7 lg:flex-col ${isMobileNavOpen ? "app-nav-open" : "app-nav-closed"}`} id="primary-navigation">
            {navigation.map((item) => (
              <NavLink
                end={item.to === "/"}
                className={({ isActive }) =>
                  `nav-link whitespace-nowrap px-3.5 py-2.5 ${isActive ? "nav-link-active" : ""}`
                }
                key={item.to}
                onClick={() => setIsMobileNavOpen(false)}
                to={item.to}
              >
                {item.label}
              </NavLink>
            ))}
          </nav>

          <button
            aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}
            className="theme-toggle mt-8 hidden w-full justify-center px-3 py-2.5 lg:inline-flex"
            onClick={toggleTheme}
            type="button"
          >
            <span aria-hidden="true">{theme === "light" ? "◐" : "☼"}</span>
            {theme === "light" ? "Dark mode" : "Light mode"}
          </button>
          <button className="theme-toggle mt-3 w-full justify-center px-3 py-2.5" onClick={() => void signOut()} type="button">
            Sign out
          </button>

          <p className="trust-note mt-8 border-t pt-5 text-xs leading-5">
            Evidence-first debugging. Uploaded text is never executed from this interface.
          </p>
        </aside>

        <main className="app-main px-5 py-7 sm:px-10 sm:py-9 lg:px-14 lg:py-12">{children}</main>
      </div>
    </div>
  );
}
