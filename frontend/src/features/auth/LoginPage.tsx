import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../app/AuthContext";
import { ApiProblemError } from "../../api/client";

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("ca@demo.munimai.local");
  const [password, setPassword] = useState("demo-ca-pass");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email, password);
      navigate("/app");
    } catch (err) {
      if (err instanceof ApiProblemError) {
        setError(err.message);
      } else {
        setError("Login failed. Please check your credentials.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F3F4F6] px-4">
      <div className="max-w-md w-full bg-white rounded-xl shadow-sm border border-gray-200 p-8">
        <div className="flex items-center gap-3 mb-6">
          <div className="h-10 w-10 rounded-lg bg-[#6E1A26] text-white font-heading font-bold flex items-center justify-center text-lg">
            M
          </div>
          <div>
            <h1 className="font-heading text-xl font-bold text-[#6E1A26]">MunimAI Workspace</h1>
            <p className="text-xs text-[#5B6470]">
              Synthetic demo environment · Simulated government sandbox
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="email" className="block text-sm font-medium text-gray-700 mb-1">
              Email
            </label>
            <input
              id="email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-[#6E1A26] focus:outline-none focus:ring-1 focus:ring-[#6E1A26]"
            />
          </div>

          <div>
            <label htmlFor="password" className="block text-sm font-medium text-gray-700 mb-1">
              Password
            </label>
            <input
              id="password"
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-[#6E1A26] focus:outline-none focus:ring-1 focus:ring-[#6E1A26]"
            />
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-md bg-orange-50 border border-[#C2410C]/30 px-3 py-2 text-sm text-[#C2410C]"
            >
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-md bg-[#6E1A26] px-4 py-2.5 text-sm font-semibold text-white hover:bg-[#58131d] disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-[#6E1A26]"
          >
            {submitting ? "Signing in..." : "Sign in"}
          </button>
        </form>

        <div className="mt-6 rounded-lg bg-[#F3F4F6] p-3 text-xs text-[#5B6470] space-y-1">
          <div className="font-semibold text-gray-800">Demo Accountant Login</div>
          <div>
            Email: <code className="text-gray-900">ca@demo.munimai.local</code>
          </div>
          <div>
            Password: <code className="text-gray-900">demo-ca-pass</code>
          </div>
        </div>
      </div>
    </div>
  );
}
