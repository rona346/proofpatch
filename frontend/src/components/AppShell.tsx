import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";

type AppShellProps = {
  children: ReactNode;
};

const navigation = [
  { label: "New intake", to: "/" },
  { label: "Investigations", to: "/investigations" },
  { label: "Settings", to: "/settings" },
];

export function AppShell({ children }: AppShellProps) {
  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <div className="mx-auto grid min-h-screen max-w-screen-2xl grid-cols-1 lg:grid-cols-[16rem_1fr]">
        <aside className="border-b border-slate-800 bg-slate-950 px-6 py-7 lg:border-r lg:border-b-0">
          <a className="inline-flex items-center gap-3" href="/">
            <span className="grid size-9 place-items-center rounded-lg bg-cyan-400 font-mono text-lg font-black text-slate-950">P</span>
            <span>
              <span className="block text-sm font-semibold tracking-wide text-white">ProofPatch</span>
              <span className="block text-xs text-slate-500">Find. Prove. Ship.</span>
            </span>
          </a>

          <nav aria-label="Primary navigation" className="mt-10 flex gap-2 lg:flex-col">
            {navigation.map((item) => (
              <NavLink
                className={({ isActive }) =>
                  `rounded-md px-3 py-2 text-sm font-medium transition ${
                    isActive
                      ? "bg-slate-800 text-cyan-300"
                      : "text-slate-400 hover:bg-slate-900 hover:text-slate-100"
                  }`
                }
                key={item.to}
                to={item.to}
              >
                {item.label}
              </NavLink>
            ))}
          </nav>

          <p className="mt-10 border-t border-slate-800 pt-5 text-xs leading-5 text-slate-500">
            Evidence-first debugging. Uploaded text is never executed from this interface.
          </p>
        </aside>

        <main className="bg-slate-950 px-6 py-8 sm:px-10 lg:px-14">{children}</main>
      </div>
    </div>
  );
}
