import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  BookOpen,
  Building2,
  CheckSquare,
  Clock,
  LogOut,
  MessageSquare,
  ShieldAlert,
} from "lucide-react";
import { useAuth } from "./AuthContext";

export function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate("/login");
  };

  const navClass = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-2 rounded-md px-3 py-2 text-sm font-medium transition-colors ${
      isActive
        ? "bg-[#6E1A26] text-white"
        : "text-gray-700 hover:bg-gray-100 hover:text-[#6E1A26]"
    }`;

  return (
    <div className="min-h-screen flex flex-col bg-[#F3F4F6]">
      <div className="bg-[#2E4A7D] text-white text-xs px-4 py-1.5 flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium flex items-center gap-1.5">
          <ShieldAlert className="w-3.5 h-3.5 text-[#E8971A]" />
          DEMO MODE · All data is synthetic. Government systems are simulated (SANDBOX).
        </span>
        <span className="text-white/90">
          MunimAI prepares drafts. Your accountant reviews them, and only a person files.
        </span>
      </div>

      <header className="bg-white border-b border-gray-200 px-6 py-3 flex items-center justify-between">
        <div className="flex items-center gap-6">
          <Link to="/" className="flex items-center gap-2.5">
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-md bg-[#6E1A26] text-white font-heading font-bold">
              M
            </span>
            <div>
              <div className="font-heading text-lg font-bold text-[#6E1A26] leading-tight">
                MunimAI
              </div>
              <div className="text-[11px] text-[#5B6470]">GST, ITC &amp; E-Way Copilot</div>
            </div>
          </Link>

          <nav className="hidden md:flex items-center gap-1.5">
            <NavLink to="/app" end className={navClass}>
              <Building2 className="w-4 h-4" />
              Clients
            </NavLink>
            <NavLink to="/app/approvals" className={navClass}>
              <CheckSquare className="w-4 h-4" />
              Approvals
            </NavLink>
            <NavLink to="/app/simulator" className={navClass}>
              <MessageSquare className="w-4 h-4" />
              Simulator
            </NavLink>
            {user?.role === "ADMIN" && (
              <>
                <NavLink to="/app/demo" className={navClass}>
                  <Clock className="w-4 h-4" />
                  Demo Panel
                </NavLink>
                <NavLink to="/app/rules-admin" className={navClass}>
                  <BookOpen className="w-4 h-4" />
                  Rules Admin
                </NavLink>
              </>
            )}
          </nav>
        </div>

        <div className="flex items-center gap-3">
          {user && (
            <>
              <div className="text-right">
                <div className="text-sm font-medium text-gray-900">{user.full_name}</div>
                <div className="text-xs text-[#5B6470]">{user.role}</div>
              </div>
              <button
                type="button"
                onClick={handleLogout}
                aria-label="Log out"
                className="inline-flex items-center gap-1.5 rounded-md border border-gray-300 px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 focus:outline-none focus:ring-2 focus:ring-[#6E1A26]"
              >
                <LogOut className="w-3.5 h-3.5" />
                Sign out
              </button>
            </>
          )}
        </div>
      </header>

      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-6">
        <Outlet />
      </main>

      <footer className="bg-white border-t border-gray-200 px-6 py-3 text-center text-xs text-[#5B6470]">
        MunimAI prepares drafts. Your accountant reviews them, and only a person files. Not legal
        or tax advice.
      </footer>
    </div>
  );
}
